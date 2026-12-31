---
name: redpen
description: "Review Claude Code's file edits change by change: on a page in the desktop app's Browser pane (Accept per change and per file, undo, comments that reach Claude, an overview of the changes by purpose), or in Cursor as its own inline diffs; the page also reviews a git work tree's whole change against a commit (a CL made over several sessions), a GitHub PR with its comments there, and a Gerrit CL (chromium-review, crrev.com) with its review threads at their lines. Use when the user invokes /redpen, or asks to review, accept or reject Claude's edits, to review a CL, to see or answer a Gerrit CL's review comments, or to see the edits in Cursor."
argument-hint: "[@SESSION] [cursor | --git [REPO] [--base REV] | --git REPO --cl CL [--tree]] [--session ID] [--workspace ID] [--clear]"
---

# redpen

Review of what Claude changed, change by change. `code/` reviews a session's file edits on the review
page (`/redpen`) and in Cursor (`/redpen cursor`). `/docdiff` (`~/.claude/skills/docdiff`, a link to
`prose/`, which holds its `SKILL.md` alone) opens a repo's doc changes here: a git review scoped to its
docs, a PR's, or the Google Docs' (below). A Gerrit CL's review, with its threads there, is `--cl` (below).

How the page, Cursor's part and the Claude Code mod behave, the record and the server, is in
`README.md` beside this file: read it to answer the user's questions about them.

## The review page

```bash
python3 ~/.claude/skills/redpen/code/review.py
```

The script starts redpen's server unless it runs, and prints the page's URL for this session,
`http://127.0.0.1:7878/code/s/<session>/`; for a session that edited no file, the page of the review it made
last (a git review, a PR's or a CL's, the Google Docs'). Open that URL in the Browser pane (`preview_start` with
`url`, or `navigate`) and tell the user it is open. Do not click Accept or Unaccept there
yourself, nor press `a`: those are the user's. `--session <id>` prints another session's page; the
server's index, http://127.0.0.1:7878/, lists every review.

`/redpen @title` (`@"a title with spaces"`, a part of the title, an alias given with `/alias`, or a
`local_…` id) is another session by the title the desktop app's sidebar shows. Find its ids:

```bash
python3 ~/.claude/skills/redpen/code/find_session.py <the title>
```

Each match is a line with the title and its `local_…` id, and under it the session's ids, the current
one first, `redpen` beside an id whose edits were recorded. Take the only match, or the one whose whole
title was given; with several that fit, list them (title, last active) and ask which. A session gets a
new id at each `/clear`, and its edits from before are under the older id: open the page of the newest
id marked `redpen` with `--session <id>`, and of an older marked one too, saying in a line that it holds
the edits from before the clear. With none marked, the session has no recorded edits: say so. The same
`@title` picks the session for `/redpen cursor`.

The page shows what the session's Edit and Write calls changed, and what its shell commands changed in
a git work tree of the files each names (by name anywhere in it, a script on its input too, by a glob,
or, for an `rm` or `mv`, by a folder; a file a script moved, named where it was, with its new place and
what the script made beside it in a new folder): a
change a command does not name is not recorded, so name the files a script or a formatter writes, or
use Edit. A git review (below) shows a work tree's every
change, whoever made it. The page names the session's agent, Claude or Codex, over its answers.

**Links into the page.** `<page URL>#<path>:<line>` opens the page at that file and line, in a view
that has it (the path from the repository's top, or absolute; `:<line>` and a range's `-<line>` may be
left out); a file of the tree with no change opens as it is. `#<path>:#<id>` opens a doc at the heading or
definition of that id. To show the user a change you speak of,
`navigate` the Browser pane's tab to such a link: the page opens it without loading again, and takes
the link off its address, so the same link opens it again later. Where the page shows Markdown or a
ReSpec spec rendered (**Rendered**, the file bar's icon of a page with an eye, or `v`), a link to a line
of such a file opens at the rendered change or block that holds the line; `v` there shows the source. While
the page shows "Loading <name>…" the file is not drawn yet: wait for it to go before you read the page or take
a screenshot.

**A review of docs.** A review of docs alone (`--docs`, or any whose work files are all Markdown or a
spec's) opens as the doc page: one bar over the rendered doc, no tabs or list. **Before**, **Diff** and
**After** show the doc as it was before the review, with its changes marked, or as it is now; in Diff a
change to review is in colour and an accepted one reads as the doc does now, faint corner marks in the margin, a
click on it showing its diff again; one edited after you accepted it is to review again and says so,
with **Show since** for what changed since, alone. Under the current change stand **Accept** and **Revise**
(with text selected, the buttons come to the selection, and in part of a change **Accept**
takes the lines of the source that text is on alone, whole lines, and says which, **Unaccept** takes them
back, and a comment is on them); the bar, one row, has the current change's place between its ↑ and ↓ ("2 of 6"), its doc's
name (its title, where it has one) says its place among the docs and lists them, and **⋯** has the source (`v`), the whole doc's
actions, the accepted changes shown, the list of docs, Overview and History. **Copy** there (and
in a doc's bar in any review; code has none) copies the doc as Markdown or formatted text with its links pointing at
the remote, and its link on GitHub, in the PR or to its Google Doc: a pick, by a click or ↓ and Enter,
copies and closes the menu, and Copy says **Copied** a moment. The list of docs goes beyond the review
too: a PR's or a work tree's has the docs its session wrote and has not committed, an issue drafted for the
PR say, and a session's the reviews it made, each opened on its own page, where a comment goes where that
page's do; Claude's own files and temporary ones stand last there, not counted, each saying what it is. In a
review that is not of docs alone, a doc shown rendered has the same ends and states, **Reviewed** picking which changes show open.
At its right it has the strip the code has: the whole doc's changes and comments, those accepted faded, and a gray box, the part on
screen, which drags; a press on a mark goes to its change.
**Reviewed**, in the header, is the page's one choice of what shows: off, what is still to review; on,
everything, the file before the review against it now, each change with its state: "✓ Accepted", its
lines muted, with **Unaccept**, **Accept** for one to review, and "To review again" with **Accept** and
**Show since** (what changed since alone, **Since accept** going back) for one edited after an accept. Selected lines there take
**Accept** for what of them is pending and **Unaccept** for what is accepted. Text selected in a change's
removed lines in the source offers the same, and its **Revise** is on those removed lines.
Cmd+F in the source finds text in removed lines too: counted, stepped to and marked as the rest. In a doc shown
rendered, Cmd+F or the bar's magnifier opens the page's own Find, in **Before**, **Diff** and **After**: a phrase is
found as the doc reads now, over struck-out words in it, and struck-out text too; matches are counted ("1 of 6") and
marked, Enter and Shift+Enter step through them, Esc closes it. If Cmd+F searches the chat instead, the app's keys are
there: a click in the page first, or the magnifier.

**Edit**, in the file bar of a changed text file, lets the user edit the file itself on the page, in its source (a
doc shown rendered goes there at the same place, and is rendered again after), in a
session's review and a git review (not a PR's, a CL's, Google Docs', two revisions' or a closed round's).
**Save** (Cmd+S) writes it and **Cancel** leaves it; till either, the page's keys, bars and offers are off, and
Cmd+Z is the editor's. The edit is pending beside what was pending; with nothing pending it is accepted as it is
written; History has it, with Undo. A file that changed on disk meanwhile is not written over: Save is refused,
and what was typed stays, to copy. You are told of the user's edits, as a diff, with their next message or
comments, not at each Save: what they wrote is theirs, so keep it, and read the file again before you change it.

**Waiting for comments.** After opening the page, keep one background Bash command
(`run_in_background`) waiting for the comments the user sends from it:

```bash
python3 ~/.claude/skills/redpen/code/review.py --wait
```

It waits on the session's page and on the git reviews made from the session, those made while it
waits too. It prints the comments as they are made and ends; those made between one wait and the next
are printed by the next as it starts. When it ends with comments, start it again at once, then answer
or act on each. A comment reaches you once: from this command, or from the `UserPromptSubmit` hook with
the user's next message, or, in Claude Code with redpen's mod, with the redpen plugin's own message
("2 new comments on the review page."), which the mod sends while you are idle or as your turn ends:
answer those the same way. While a git review of the session's has no command waiting and no mod sends
its comments on, the hook says so with the prompt: start the command then.
A comment the user has typed and not sent stays in their browser (the page keeps it as typed, and opens
it again in its box after another file or a reload): nothing of it reaches you, by any of these, until they
send it. Sent, it goes once: its box's **Revise** (and **Add reply**, **Ask**, …) is held, taking no click,
till the server has it, and comes back only where the server refused it. Any other button whose action goes
on after the click (**Accept**, **Resolve**, **Push**, a file opened, …) is held so till it is done.

Each comment names its file and lines and quotes them as the user saw them, and carries its id; one on
"the whole file" quotes nothing. A comment "of the accepted text" or "of the file as it was before your
edits" is on lines the file may no longer have. No view shows a file's text as accepted alone: an edit
you made after the user accepted part of the file shows where it is, to review again, and a thread made on
the accepted text stands on the file as it is now, at the lines it quotes. A reply names the thread it is in. A thread on a line
within a change stands under the change's last line and its bar: a commented line you rewrite as several
keeps them together, with **Accept** right under them. In a new file, all one change, it stands under its
own line. A comment on an
item of the overview names the item and quotes it, its text and its blocks; one on a folder names
the folder and lists its changed files. Answer them the same way.

**Answering on the page.** Besides what you say in the chat or change in the files, put a short answer
under each comment, so the user reads it where they asked: two or three sentences, the answer and at most
the one reason it holds, and no list unless its parts are truly separate. The page draws its Markdown
(fenced code, lists, `code`, **bold**, web links):

```bash
python3 ~/.claude/skills/redpen/code/review.py --answer <comment id> <<'EOF'
The answer.
EOF
```

After a change made in answer to the comment, add `--change <file>:<line>` (the line in the file as it
is now, or the file alone): the answer then links to the change, and the user goes to it with one click
and resolves the thread.

**Writing the overview.** When the user presses Describe, the waiting command (or the hook) prints an
ask for an overview, naming the review, unless the Claude Code mod took it first for a fork of the
session (below). Write it as JSON on stdin of

```bash
python3 ~/.claude/skills/redpen/code/review.py --outline <review> <<'EOF'
{"items": [{"title": "…", "text": "…", "blocks": [{"path": "/abs/file", "start": 10, "end": 24, "note": "…"}]}]}
EOF
```

Items by purpose, in the order to read them; lines from 1 in the file as it is now, or with
`"side": "orig"` in the file as it was (lines taken away, a deleted file); no start and end for a whole
file. The command keeps each block's lines to find them again, refuses a path the review does not have
or lines its file does not have, saying which, and lists the changes no block covers: add each to an
item, unless it needs no word. Leave out the files the project generates. `--outline` also takes an update
of the overview there is, `{"keep": [<numbers of its items that still hold>], "items": [...]}`, each new item
with `"replaces": <number>` in the place of the one it rewrites, else after them. Writing one answers the ask
still waiting. The page does not show an overview asked for before the session's latest edits. The
redpen plugin asks the same, when the user opens the review and at the end of a turn that edited the
work, with no overview or one older than those edits, of a fork of the session with no tools
(`$.model.fork`): nothing shows in the chat, and the fork's
answer, the JSON alone, goes to `--outline` by the plugin, not by you.

**Writing a PR review's text.** A PR review's drawer is **Review**: the text of the user's review, which
GitHub shows over the review's comments, then what goes to GitHub with it and how, then the PR's changes
by purpose (the overview, asked for by its own Describe). Its comments are listed apart, in **Comments**. When the user presses **Write**
there, the waiting command (or the hook) prints an ask for the text, with their drafts in the docs'
order and the text there is. Write it as JSON on stdin of the same command:

```bash
python3 ~/.claude/skills/redpen/code/review.py --outline <review> <<'EOF'
{"body": "<the review's text, Markdown>"}
EOF
```

What the review comes to in a sentence or two, then its main points in the comments' order, a line or
two each: what the comments bear out, not the comments again, and nothing they do not say. The user
edits it on the page; a text they edited is kept, and the command refuses a new one until their **Write
again** asks for it. `"body"` and an overview's `"items"` may go in one JSON. A push sends the text at
the head of the pending review, and the drawer's **Submit…** (Comment, Approve or Request changes; it
needs `GITHUB_TOKEN` in the server's environment) pushes and submits the review on the user's second
click. Pushing and submitting are the user's clicks alone: never do either for them.

**Drafting a PR review's comments.** To propose comments on a PR (or on a Gerrit CL, whose threads take
replies too: "A review of a Gerrit CL" below), put them on its review page as drafts,
JSON on stdin of

```bash
python3 ~/.claude/skills/redpen/code/review.py --draft <review> <<'EOF'
{"comments": [{"path": "docs/a.md", "start": 12, "end": 14, "text": "…"}]}
EOF
```

Each draft's `text` is two to four sentences. `path` absolute or from the repository's top; lines from 1
in the file as the PR's head has it, or with `"side": "orig"` as it was at the base commit; no start and
end for the whole file. The command refuses them all if one names a file the PR does not change (GitHub
takes a comment there alone) or lines its file does not have, and says which go in the review's text,
their lines being in no hunk of the diff.
The drafts are the user's to read, delete and post, among their own: each says in the drawer's list and in its thread that it is
your draft, **To accept**, and until they accept it (**Accept**, or **Edit**) it settles no thread and leaves with
nothing: Push, Submit and **Copy all as one text** take the user's drafts alone. Its own **Accept, copy & open on GitHub ↗**
does it all in one click: the draft is theirs, copied, and the place to paste it open, its lines or the thread it answers. Reworded by you after that, it is to accept anew. So it is after the
user's **Unaccept**, on a draft of yours they accepted and that is not on GitHub yet: yours again, with their edits to its text. Write the review's text from them
(above) once they stand.

**Asked about a draft.** The user's **Ask Claude** under a draft reaches you as a comment does: it
quotes the draft as it reads and gives the draft's id. Answer under it with `review.py --answer
<comment id>`. Where they want the draft itself to read otherwise (shorter, with the reason added),
reword it by its id, still in two to four sentences even where the rewording adds a proposal or a reason,
and it stays a draft of yours for them to accept, anew where they had, and post:

```bash
python3 ~/.claude/skills/redpen/code/review.py --draft <review> <<'EOF'
{"comments": [{"id": "<draft id>", "text": "…"}]}
EOF
```

Change no file of the PR for such an ask, and send nothing to GitHub.

**Asked about a PR.** Where a session made a PR's review, a new comment there is **Ask Claude** by
default, a conversation with you that stays on the page, and **Draft for GitHub** beside it makes it a
draft instead. Such a comment reaches you as a comment does, with "Ask:" before it: answer it with
`review.py --answer`, change no file of the PR, and send nothing to GitHub. The user turns the
conversation into a draft with one click: **Draft for GitHub** at its foot takes your last answer (or
their comment, with none yet), **Draft this** on an answer takes that one; the draft is then yours, for
them to accept or edit, the conversation under it. So where they ask you for a comment, answer with the
comment as it should read, two to four sentences. Where they ask you to draft it yourself, put it over the
conversation by the id of their comment, not at a path and lines, which would leave the page two boxes for
the one matter:

```bash
python3 ~/.claude/skills/redpen/code/review.py --draft <review> <<'EOF'
{"comments": [{"thread": "<comment id>", "text": "…"}]}
EOF
```

The page's **Commit** asks for a commit message; the redpen plugin drafts it by a fork of the session
(`review.py --ask-commit` prints the question, `--commit-message` keeps the answer, JSON
`{"<work tree>": "<message>"}` on stdin, `--commit-message-failed <why>` says none came); the page waits
three minutes at most. It lists the files to commit and those left out, by why: still to review, or edited
elsewhere (changed outside the session too, so not the session's alone: committed whole only once the user
ticks it). A commit, the page's or one from a terminal, closes the review's round: what it took of the
session's changes leaves the page (History's "Committed in <sha>" line opens it again with Undo), the
page shows only what no commit took yet, and Commit, with nothing left to take, is not offered. **Rounds**,
by the title, lists the rounds the commits closed; each opens as a page to read, what that commit took,
where a comment still reaches you (answer it as any other: your edit lands in the current round);
`review.py --round` lists them and `review.py --round COMMIT` prints one's URL. The user
commits from the page,
**Commit and push** by default or **Commit only**: never commit for them there.

### A patch of the session's work

When the user asks for a review of one patch of several ("redpen for #1"), scope the session's review to its
files and open the page it prints:

```bash
python3 ~/.claude/skills/redpen/code/review.py --scope <path> ...
```

Relative paths read from the folder it runs in. A file of the patch the recorder did not see is taken in, from
its text when the session began, what a commit since took of it shown accepted; a file it cannot take, it
names. The review, its overview and Commit then
cover the patch alone; `--scope` with no paths shows the whole work again. A file holding hunks of two
patches shows whole: tell the user which of its hunks are this patch's.

### A git review

```bash
python3 ~/.claude/skills/redpen/code/review.py --git [REPO] [--base REV] [--scope PATH...] [--docs]
```

Every file of a git work tree that differs from a commit, whoever changed it, untracked files included:
for a whole change, such as a CL made over several sessions. `REPO` is a folder in the work tree
(default: the current one). The base is the commit the work tree and `REV` both come from:
`--base origin/main` for a branch with its commits, `--base HEAD` for uncommitted work alone; with no
`--base`, the branch's upstream, else `HEAD`. Open the URL it prints,
`http://127.0.0.1:7878/code/s/git-<folder>-<path hash>-<commit>/`, as above. Its comments reach the
session that ran the command last, through the same waiting command.

`--scope` with files or folders shows their changes alone; `--docs`, the Markdown files and ReSpec specs'
files alone, on the doc page: for a review of a repo's docs. The scope stays with the review through the
next `--git` till `--scope` with no paths. git looks in the scope's paths alone: in a large work tree
(Chromium's) scope a review to its change's paths, or every search for changed files reads the whole tree. Its **Commit** offers the files whose changes the user accepted
all of, whoever made them, with a message the redpen plugin drafts by a fork of the session that ran it:
never commit for them there. A review against `HEAD` follows it: after a commit what it took leaves the
review, under the same URL, and what was accepted of the rest stays accepted.

### A review of two revisions (a PR)

```bash
python3 ~/.claude/skills/redpen/code/review.py --git REPO --base REV --head REV [--pr PR] [--scope PATH...] [--docs]
```

Every file that differs between two commits, no work tree's: a GitHub PR's, with `--pr` (its URL,
`owner/repo#N`, or `N` for the origin remote's), run against a clone of its repo, the same clone for
every PR of that repo; with none there yet, make a blobless one (the review keeps the head's texts, so the
clone needs no files checked out):

```bash
clone=~/.docdiff/clones/<repo>
[ -d "$clone" ] || git clone -q --filter=blob:none --no-checkout <repo url> "$clone"
git -C "$clone" fetch -q origin main
git -C "$clone" fetch -q origin "pull/<N>/head"
head=$(git -C "$clone" rev-parse FETCH_HEAD)
base=$(git -C "$clone" merge-base origin/main "$head")
```

then `--git "$clone" --base $base --head $head --pr <owner>/<repo>#<N>`. Base is the merge base, as on
GitHub, so changes that landed on main since do not show as reverted. Accept marks a change reviewed; there
is nothing to reject into nor to commit, and the page offers neither. Run again with the PR's new head,
what was accepted stays; once GitHub names a newer head than the review's, **behind ↻** after the PR's
link on the page does that on a click, and its toast's **Show what changed** then shows what the pushes
since changed. **Whole PR ▾** beside that link shows only what the PR changed since the user's last review of
it, or since an older push (below, "Since an older version"). With `--pr`, the page links the PR on GitHub (the header's title; on the doc
page **PR #N ↗** in its bar and in **⋯**), and each change its lines among the PR's files (**GitHub
↗**); the PR's comments on GitHub show as threads of their own, each with **Open on GitHub ↗**,
**Reply**, which drafts a reply in the thread (or asks you about it, as on a CL's, below), and, with
`GITHUB_TOKEN`, **Resolve**; the user's comments are
asks of the session that made the review (**Ask Claude**, above) or drafts for GitHub, which reach no
session: **Push as pending**, in the **Review** drawer, sends them as the user's pending review, a reply into its thread,
never submitted, which they submit on GitHub; each goes to the lines its text stands at now, and one whose
lines the PR has deleted since, or rewritten so that nothing tells where they are, is held back, its box
open and saying so. Without `GITHUB_TOKEN` in the server's environment the user posts them by hand, each with its
own **Copy & open on GitHub ↗**, the review's text too, and submits the review there. **Copy all as one text**, last in that
drawer, copies the review's
text, then the drafts as Markdown, in the docs' order, each with a link to its lines in the
PR, for a chat or a mail: a reply misses its thread so. The bar's **‹ 5 to do | 12 comments ›** is one control: **To do** counts what
is the user's to do (to accept, to redo, to resolve, to post), the other all of them; one pressed opens its list and
is the one **‹** **›** (`Shift+t` and `t`) step through, reading then the place of the one in sight ("3 of 12"). The
to-dos are the ones chosen while there are any; ↑ ↓
and `n` `p` step through the changes alone. Their list is the **Comments** drawer, apart from
**Review**: a compact row a comment, its place as its title, a link to its lines on the page, then
**GitHub ↗** to its lines in the PR, or a draft's own **Copy & open ↗** (**Accept, copy & open ↗** on yours) and **✕**, and its chip, what it is and its
first line. A comment's colour and its chip say whose turn it is, the same in the thread, the drawer, the margin and the
header's count: warm and filled, it waits on the user (**To accept**, your draft or reply; **To resolve**, a thread open on
the forge; **To redo**, a draft no push takes); slate and outlined, nothing is left to do with it here (**To post**, the
user's draft or reply; **Pending on GitHub**; **Waits for Claude**); grey, it is over (**Answered**, **Resolved**). The
user's draft (accepted, or their own), ready to post, with nothing said of it since, folds to
one line on the page, with **Copy & open on GitHub ↗**, and so does a thread their reply answers: opened, the reply stands
first, the earlier thread under it, folded. A conversation with you, answered, is one line too, with your last answer's first words,
**Reply** and **Resolve**; it stays open for an answer that comes while the page is open. Stepped to, it stays folded, as a resolved thread does; a click opens it. The **Review** drawer has the text and, under it, **To GitHub**: how many drafts are to accept and to
post, each count a way to the first, and Submit or Push. Without `--pr`, its comments reach the session that ran
the command last, as a git review's.

### Since an older version of a PR or a CL

**Whole PR ▾** (**Whole CL ▾**), beside the link to it on either page, switches the review to what the change
changed since an older version of it, and back: since the user's last review there (another's, named, where
they made none), since an older push of the PR, or since an older patch set of the CL. A version with nothing
to show since is off and says why (nothing new, only rebased since), and with no older version there is no
menu. Each is a page of its own, `…-since/?v=<version>`, which Back leaves and a link opens again.

The older version is rebased onto the review's base for that (its own change merged into the base's texts,
each conflict resolved as the newer text resolves it), so a branch rebased onto a newer main shows nothing
main brought in, and where the rebase conflicted, what its resolution changed and none of main's lines taken
away. The page lists and counts only what changed since, with **Reviewed** on too; the change's other files
are there unchanged, so every thread opens at its lines in either view. The drafts are the same in both, on
the lines the forge has them on; one on lines that only the older version had goes on no line, and says so.
Accepting is one act on a change, whichever view it is made in: accepted in one, a change is accepted in the
other, and so with **Unaccept** and **Undo**, which either view's History offers. Where a change of the whole
holds lines of the older version and lines edited since, accepting the edit in the since view leaves the
older version's lines to review in the whole. A version's commit is fetched when the user chooses it and the
checkout has it not.

### A review of a Gerrit CL

```bash
python3 ~/.claude/skills/redpen/code/review.py --git REPO --cl CL [--head REV] [--base REV] [--tree]
```

A CL's commit against its parent, with the CL's threads on Gerrit at their lines: `CL` is its number, its
URL (`https://chromium-review.googlesource.com/c/chromium/src/+/<N>`) or `https://crrev.com/c/<N>`; a number
alone is on the host depot_tools keeps for its branch, else on chromium-review. `REPO` is the checkout that
has the CL's commit, never written: the head is the CL's branch there (the one `git cl` made the CL from),
else `HEAD`, or `--head`; the base its parent, or `--base` for a CL of several commits. Gerrit is read with
no credential, as a public change is. The review is the CL's, whatever its revisions: run again after an
amend, what was accepted stays.

With `--tree`, the code is the work tree's as it is now, the CL's commit with the edits not amended yet
(new files too, where they lie in or under the folder of a file the CL changes and not in a hidden folder
such as `.claude/`, a tool's own; a new file elsewhere once `git add -N` names it),
and the CL's threads stand at their lines there, a thread whose lines were edited away **outdated**: one
page for the code being reworked and what the CL's reviewers said of it. It is a review of its own beside
the CL's, read anew from the work tree as its page loads; the drafts are the same on both pages, a reply
drafted on either under its thread on both, wherever the thread stands there. A rebase of the CL's branch
(`git rebase-update`) moves the review onto the new base at that read, as `--tree` run again would, what
was accepted kept where it fits. While the clone has another branch checked out (one whose history has not
the CL's commit, another CL's in a clone CLs share), the work tree is not read: the page keeps what it read
last, its header saying **not checked out** and why, and `--tree` refuses.
The redpen plugin's row opens it for any session whose edits in that work tree it holds, whoever ran
`--tree`: a session reworking the CL is led to its threads, not to a page of its own edits alone, even
when it also edited files of another repository, which its own page shows. Opened so, its comments
and thread asks (**Ask Claude**) reach that session, until the one that made it runs `--tree` again.
A session that runs `--threads` or `--draft` on a CL's review takes its asks the same way, however its
tab reached the page; the page names the session an ask goes to.

The first of its **Whole CL ▾** menu's versions (above, "Since an older version") is **Since patch set N**, the
latest: what the work tree changed since it was uploaded. That one is read with the work tree, its commit
fetched from Gerrit's git host the first time the page loads; until then the menu is not there.

The page is a PR's review in Gerrit's words (above), with these differences:

- The CL's description is a file of the review, `COMMIT_MSG`, numbered as Gerrit numbers it.
- Every thread on Gerrit shows at its lines, with **Open on Gerrit ↗** and whether it is
  resolved. An open one is **To resolve**, in its box, in the Comments drawer and in the header's count (a PR's open
  review threads alike). An AI reviewer's comment has an **AI** chip after its author's name, and its thread one in the
  Comments drawer. A resolved one is hidden, as a PR's resolved threads are, till **Show** at the end of the Comments
  drawer's list of all shows them (one line each, which opens), or while a draft made after it was
  resolved replies to it. A draft of a reply whose thread was said in and resolved on Gerrit after the
  draft was made (the user answered there in other words, say "Acknowledged" for a drafted "Done, …")
  leaves the drafts as a posted one does, and what was asked under it goes with the thread, hidden with it. A thread made on an older patch
  set stands where its lines are now, its note saying which patch set; where they read otherwise now, or are lines the
  file has several of (`} else {`) with none between the lines around them then, where
  they stood (between the lines around them then, else the line it was at), marked **outdated**, with the lines as they were, and so in its line in the
  Comments drawer: an open one there is likely what an edit answered, still to resolve on Gerrit. A thread on the patch set as a
  whole, or on a file the review has not, is on `COMMIT_MSG`, its note saying what it is on; with
  `--tree`, one on a file of the CL that the work tree renamed is on the file as named now, at its lines,
  its note saying the name it was made on.
- Every action on a thread makes or edits a draft; nothing is posted. An open thread's foot has Gerrit's
  quick replies, **Ack** and **Done**, each a draft of that word with its **Resolved** ticked, and
  **Reply**, one box for the reply: **Save draft** (Enter) keeps what is written as the draft, **Ask
  Claude** asks you to draft it, as what is written says, or as you see fit with nothing written. A thread
  that has a draft of a reply has none of these: one reply at a time, done on the draft itself, which
  stands in the thread's box: ‹ › step to the two as one, and count them once.
- A reply you drafted, with `resolved` or not, waits for the user: its thread stays open,
  neither grey nor folded, among the header's to-dos, stepped to as any other. Its draft
  reads **To accept**, with **Accept & resolve** (**Accept** where it resolves nothing), **Leave open** (the
  reply alone, still to accept), **Edit**, **Ask Claude** and **Accept, copy & open on Gerrit ↗**, which accepts it as it copies it. Accepted, or reworded
  by the user, it is theirs, and only then is the thread resolved here, where the reply says so. Reworded
  by you since, it waits again, as it does after the user's **Unaccept** (on one that resolved its thread, once
  **Reopen** opened it). A PR's thread waits so too; a reply resolves nothing there.
- Resolved is the thread's state, its draft the comment that goes with it. **Ack**, **Done**, an accepted reply that resolves, or
  **Resolve** on a draft of a reply (which accepts yours as it reads) resolves the thread here: it folds to one line, **To post** "Your reply to … that resolves the thread", with
  the draft's **Copy & open on Gerrit ↗**, as a thread any reply of the user's answers does (stepping to it keeps it folded). Opened, it has the
  reply first, with no Accept, Edit nor Ask, only **Reopen**
  (which takes Ack or Done away, and leaves a written reply open, to edit). **Copy & open**'s toast says to
  tick (untick) Resolved on Gerrit as you post it.
  A comment on any line or file of the CL is a draft too.
- **Ask Claude** under a thread reaches you with "Ask:" before it and the `--draft` line to use: draft the
  reply with `{"thread": "<id>", "text", "resolved": true|false}` (`true` where the reply says it is done),
  or reword the thread's draft by its id (`{"id", "text", "resolved"}`), then say in a line with
  `--answer` what you drafted.
- Nothing is posted to Gerrit from here: the user posts each draft by hand, one at a time. Its
  **Copy & open on Gerrit ↗** (**Copy & open ↗** in the Comments drawer;
  **Accept, copy & …** on one of yours not accepted yet, which it accepts)
  copies its text and opens its thread, or its lines, on Gerrit in a new tab (in the Claude app, in your
  default browser, as every link of the web on the page), to paste it there. Its
  card has one state: **To accept** while it is yours (Claude's), with **Accept**; **To post** once the
  user accepted or reworded it, wrote it, or resolved the thread with it. Nothing marks it posted by hand:
  a draft whose words Gerrit's thread has, but for spaces, in a comment made after the draft (a reply's in
  its thread, another's as the first comment of a thread on its file) is posted, and leaves the drafts and
  their count once the page reads Gerrit again; one reworded while pasting leaves too where the thread is
  resolved, else is deleted with its ✕. The Review drawer's **Copy all as one text** copies them all,
  each its place linked, for a chat or a mail: in the CL's Reply they would answer no thread. A push is
  parked, as a PR's to GitHub is with no `GITHUB_TOKEN`: only a server started with
  `REDPEN_GERRIT_PUSH` in its environment offers **Push N to Gerrit**, which saves the drafts on the CL
  as drafts of the user's own, a reply in its thread, for them to send there (**Reply**), with
  depot_tools' `git-credential-luci` sign-in asked at each push for a `*.googlesource.com` host alone.

To answer the CL's threads for the user, read them, with their ids and places, and under each the
drafts that answer it already (reword one by its id rather than draft a second):

```bash
python3 ~/.claude/skills/redpen/code/review.py --threads <review>
```

then draft a reply in each, `{"comments": [{"thread": "<thread id>", "text": "<the reply>", "resolved": true}]}`
on `--draft`'s stdin (above), for the user to accept, reword and post; `resolved` ticks the draft's Resolved, which counts once they accept it
(`true` for a reply that says it is done, `false` for one that waits on the reviewer; left out, the thread
stays as it is). A change of the code a thread asks for, make in the
checkout as any edit: it is reviewed in the session's own review, and the CL's review shows it once it is
amended into the CL's commit and the command is run again. A change to propose without making it goes in
the reply as a suggested change (a fenced `suggestion` block, which **Suggest** in the box writes).

### A review of Google Docs against their Markdown

```bash
python3 ~/.claude/skills/redpen/code/review.py --gdocs EXPORT [--publish CMD] [--refresh CMD]
```

What a push would change in each Google Doc, from gdocsync's export (its tag `google` the Google Docs'
text, its work tree the Markdown's). Accept marks a change to publish; **Publish N to Google Docs** runs
`--publish` per doc (`{file}`, `{target}`: gdocsync's `push {file} --target {target} && export {file}`),
**↻ Google Docs** runs `--refresh` (`export`). The docs' open comments show as threads, read only. A
change accepted and committed on the page, in the review of the repo's own edits, comes to this review
accepted (accept once); `gdocsync.py browse` opens both. Push to a Google Doc other people read only on
the user's go: Publish is the user's click.

## In Cursor

```bash
python3 ~/.claude/skills/redpen/code/cursor.py
```

The script writes each file this session edited, with its baseline, into Cursor as Cursor's own inline
diffs, with Keep and Undo. Then tell the user to reload the Cursor window that holds the files (Command
Palette → "Developer: Reload Window"), and pass on what the script printed: which workspace got how
many files, and any skips. `--workspace <id>` picks the workspace, `--session <id>` another session,
`--clear` takes every such diff away.

## After changing redpen

- `python3 -m unittest discover -s ~/.claude/skills/redpen/code/tests` tests `review.py` and
  `recorder.py`, in a scratch home, in a few seconds; `claude plugin test ~/.claude/skills/redpen/code/mod`
  tests the Claude Code mod. Run them after a change to any of them.
- The server runs `code/` as it is on disk; only a change to `base/server.py` needs
  `python3 -I ~/.claude/skills/redpen/base/server.py --restart`. Its log is `~/.redpen/server.log`.
- The mod reaches an open session with `/reload-plugins`, the Cursor extension with `install.py` and a
  window reload; installing either is the user's to do (README, "Setup").
- `codex/SKILL.md` is this skill for Codex: a change to how the page or its commands are used goes into
  both. A change to `codex/hooks.json` reaches Codex once the user copies it and trusts it again (README,
  "code/ in Codex").
