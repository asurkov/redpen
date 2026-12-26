---
name: redpen
description: "Review Codex's file edits change by change: on a local page (Accept per change and per file, undo, comments that reach Codex, an overview of the changes by purpose), or in Cursor as its own inline diffs; the page also reviews a git work tree's whole change against a commit (a CL made over several sessions), a GitHub PR with its comments there, and a Gerrit CL (chromium-review, crrev.com) with its review threads at their lines. Use when the user invokes redpen, or asks to review, accept or reject Codex's edits, to review a CL, to see or answer a Gerrit CL's review comments, or to see the edits in Cursor."
---

# redpen

Review of what Codex changed, change by change: redpen's skill for Codex. Its scripts are Claude Code's
(`../SKILL.md` is that skill), and Codex's hooks (`hooks.json` beside this file) keep the record of this
thread's edits. How the page, Cursor's part, the record and the server behave is in `../README.md`: read
it to answer the user's questions about them.

**Outside the sandbox.** Each `review.py` and `cursor.py` command below writes `~/.redpen` and reaches
redpen's server at 127.0.0.1:7878, which the sandbox blocks: run it outside the sandbox from the start
(escalated), unless a rule allows it already. The commands take this thread's id from
`$CODEX_THREAD_ID`; one that names another session (Codex started from a Claude Code session) takes
`--session <this thread's id>`.

## Codex chat aliases

For `$redpen @NAME`, resolve the chat with
`python3 ~/.agents/skills/alias/scripts/threads.py get NAME`, quoting the name as one argument.
Use the returned Codex thread ID with `--session` for the requested review. If lookup fails,
report it and stop. Never fall back to the current thread for a named review.

## Default invocation

When invoked as `/redpen` or `$redpen` without another request, open a review of
**the relevant change just made in this thread**, scoped to its files. Take the
file list from the task and the edits made for it; include its additions,
deletions and moved files. Expand a folder into the explicit files changed for
this task: session scopes take file paths, not directory paths. Exclude other
tasks' files and unrelated working-tree edits. Do not select another session or
start a git review unless the user asked for one.

Rebuild the explicit scope on every invocation, even if a review tab is open.
Check the task paths against `git status --short --untracked-files=all` and
`git diff HEAD --name-status` in the relevant work tree. Omit landed files.
Check both paths of moves and include new files. Reopen the scoped URL so the
page refreshes. The previous patch filter expires once the patch lands.

Use the explicit current thread id even when `CLAUDE_CODE_SESSION_ID` is set:

```bash
python3 ~/.claude/skills/redpen/code/review.py --session "$CODEX_THREAD_ID" --scope <file> <file> ...
```

`--scope` also takes in explicitly named changed files the recorder missed,
using HEAD as their baseline; a missing hook record is not a reason to open
the index or review the whole working tree. Inspect any `Not in the review`
messages and verify the review's file list contains only the intended change.
A named file shows its whole diff, so disclose unrelated hunks in the same file
rather than claiming the scope separates them.

Open only the review-specific `/code/s/<current-thread>/` URL printed by the
command. **Never open the review index (`http://127.0.0.1:7878/`) as a fallback.**
If no relevant changed files can be identified or taken in, explain that and
stop instead of opening the list or guessing another review. When the user
explicitly asks for the whole thread's work, use `--session "$CODEX_THREAD_ID"
--scope` with no paths to clear the scope.

## The review page

```bash
python3 ~/.claude/skills/redpen/code/review.py --session "$CODEX_THREAD_ID" --scope <file> <file> ...
```

The script starts redpen's server unless it runs, and prints the page's URL for this thread,
`http://127.0.0.1:7878/code/s/<thread>/`. Open that URL in the in-app browser, or else with `open <URL>`
in the default browser, and tell the user it is open. Do not click Accept or Unaccept there
yourself, nor press `a`: those are the user's. `--session <id>` prints another session's page; the
server's index, http://127.0.0.1:7878/, lists every review.

The page shows what the thread's patches changed, and what its shell commands changed in a git work
tree; a git review (below) shows a work tree's every change, whoever made it.

**Links into the page.** `<page URL>#<path>:<line>` opens the page at that file and line, in a view
that has it (the path from the repository's top, or absolute; `:<line>` and a range's `-<line>` may be
left out); a file of the tree with no change opens as it is. `#<path>:#<id>` opens a doc at the heading or
definition of that id.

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
the remote, and its link on GitHub, in the PR or to its Google Doc. Cmd+F (Ctrl+F) in the page, or the bar's
magnifier, opens the page's own Find over a doc shown rendered, in **Before**, **Diff** and **After**: a phrase is
found as the doc reads now, over struck-out words in it, and struck-out text too; matches are counted ("1 of 6") and
marked, Enter and Shift+Enter step through them, Esc closes it. The list of docs goes beyond the review
too: a PR's or a work tree's has the docs its session wrote and has not committed, an issue drafted for the
PR say, and a session's the reviews it made, each opened on its own page, where a comment goes where that
page's do; Codex's own files and temporary ones stand last there, not counted, each saying what it is. In a
review that is not of docs alone, a doc shown rendered has the same ends and states, the tab picking which changes show open.

**Comments.** The comments the user sends from the page reach you with their next message: the
`UserPromptSubmit` hook adds them. When the user asks you to wait for their comments, run

```bash
python3 ~/.claude/skills/redpen/code/review.py --wait
```

and keep waiting on it: it prints the comments as they are made and ends. Act on them, then run it again,
until the user says they are done. A command left running does not wake you once your turn ends.
A comment the user has typed and not sent stays in their browser (the page keeps it as typed, and opens
it again in its box after another file or a reload): nothing of it reaches you until they send it.

Each comment names its file and lines and quotes them as the user saw them, and carries its id; one on
"the whole file" quotes nothing. A comment "of the accepted text" or "of the file as it was before your
edits" is on lines the file may no longer have. A reply names the thread it is in. A comment on an
item of the overview names the item and quotes it, its text and its blocks; one on a folder names
the folder and lists its changed files. Answer them the same way.

**Answering on the page.** Besides what you say in the chat or change in the files, put a short answer
under each comment, so the user reads it where they asked: two or three sentences, the answer and at most
the one reason it holds, and no list unless its parts are truly separate. A draft comment for a PR
(`review.py --draft`), one reworded when the user asks about it included, is two to four sentences, even
where the rewording adds a proposal or a reason. The page draws its Markdown (fenced code, lists, `code`,
**bold**, web links):

```bash
python3 ~/.claude/skills/redpen/code/review.py --answer <comment id> <<'EOF'
The answer.
EOF
```

After a change made in answer to the comment, add `--change <file>:<line>` (the line in the file as it
is now, or the file alone): the answer then links to the change, and the user goes to it with one click
and resolves the thread.

**Writing the overview.** When the user presses Describe, an ask for an overview, naming the review,
comes with their next message or from the waiting command. Write it as JSON on stdin of

```bash
python3 ~/.claude/skills/redpen/code/review.py --outline <review> <<'EOF'
{"items": [{"title": "…", "text": "…", "blocks": [{"path": "/abs/file", "start": 10, "end": 24, "note": "…"}]}]}
EOF
```

Items by purpose, in the order to read them; lines from 1 in the file as it is now, or with
`"side": "orig"` in the file as it was (lines taken away, a deleted file); no start and end for a whole
file. The command keeps each block's lines to find them again, refuses a path the review does not have
or lines its file does not have, saying which, and lists the changes no block covers: add each to an
item, unless it needs no word. Leave out the files the project generates. Where the ask says so, add
the commit message of the changes in each git work tree, `"commit": {"<work tree>": "<message>"}`: the
page's Commit offers it once they are reviewed.

### A git review

```bash
python3 ~/.claude/skills/redpen/code/review.py --git [REPO] [--base REV] [--scope PATH...] [--docs]
```

Every file of a git work tree that differs from a commit, whoever changed it, untracked files included:
for a whole change, such as a CL made over several sessions. `REPO` is a folder in the work tree
(default: the current one). The base is the commit the work tree and `REV` both come from:
`--base origin/main` for a branch with its commits, `--base HEAD` for uncommitted work alone; with no
`--base`, the branch's upstream, else `HEAD`. Open the URL it prints as above. Its comments reach the
thread that ran the command last, the same ways.

`--scope` with files or folders shows their changes alone; `--docs`, the Markdown files and ReSpec specs'
files alone, on the doc page: for a review of a repo's docs. The scope stays with the review through the
next `--git` till `--scope` with no paths. Its **Commit** offers the files whose changes the user accepted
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
what was accepted stays. With `--pr`, the PR's comments on GitHub show as threads of their own, read
only, each with **Open on GitHub ↗**. Its comments reach the session that ran the command last, as a
git review's. With `--pr`, a new comment is **Ask Claude** by default, a conversation that stays on the
page, or **Draft for GitHub**: the ask reaches you with "Ask:" before it; answer it with `review.py
--answer`, change no file of the PR, and send nothing to GitHub. The user turns the conversation into a
draft with one click, its text your last answer (or the answer they pick), so where they ask for a
comment, answer with the comment as it should read, two to four sentences.

### A review of a Gerrit CL

```bash
python3 ~/.claude/skills/redpen/code/review.py --git REPO --cl CL [--head REV] [--base REV]
```

A CL's commit against its parent, with the CL's threads on Gerrit at their lines: `CL` is its number, its
URL (`https://chromium-review.googlesource.com/c/chromium/src/+/<N>`) or `https://crrev.com/c/<N>`; a number
alone is on the host depot_tools keeps for its branch, else on chromium-review. `REPO` is the checkout that
has the CL's commit, never written: the head is the CL's branch there (the one `git cl` made the CL from),
else `HEAD`, or `--head`; the base its parent, or `--base` for a CL of several commits. Gerrit is read with
no credential, as a public change is. The review is the CL's, whatever its revisions: run again after an
amend, what was accepted stays.

The page is a PR's review in Gerrit's words (above), with these differences:

- The CL's description is a file of the review, `COMMIT_MSG`, numbered as Gerrit numbers it.
- Every thread on Gerrit shows at its lines, read only, with **Open on Gerrit ↗** and whether it is
  resolved. A resolved one is hidden, as a PR's resolved threads are, till **Resolved · N** after the
  thread count in the header shows them (one line each, which opens), or while a draft made after it was
  resolved replies to it. A draft of a reply whose thread was said in and resolved on Gerrit after the
  draft was made (the user answered there in other words, say "Acknowledged" for a drafted "Done, …")
  leaves the drafts as a posted one does, and what was asked under it goes with the thread, hidden with it. A thread made on an older patch
  set stands where its lines are now, its note saying which patch set; where they read otherwise now, on
  the line it was at, marked **outdated**, with the lines as they were. A thread on the patch set as a
  whole, or on a file the review has not, is on `COMMIT_MSG`, its note saying what it is on.
- **Reply** in a thread drafts a reply to it (**Draft reply**), or asks you about it (**Ask Claude**): the
  ask reaches you with "Ask:" before it, and the user turns your answer into the draft with **Draft this**.
  A comment on any line or file of the CL is a draft too.
- Nothing is posted to Gerrit from here: **Copy N drafts** copies the drafts as Markdown, each with the
  link to the thread it answers or to its lines in the latest patch set, for the user to post on the CL.
  Posting from here would need a Gerrit credential of the user's (`git credential-luci`, or
  `.gitcookies`) in the server's environment, to write them as the user's drafts there (`PUT
  /a/changes/<N>/revisions/<patch set>/drafts`): not built.

To answer the CL's threads for the user, read them, with their ids and places:

```bash
python3 ~/.claude/skills/redpen/code/review.py --threads <review>
```

then draft a reply in each, `{"comments": [{"thread": "<thread id>", "text": "<the reply>"}]}` on `--draft`'s
stdin (above), for the user to read, reword and post. A change of the code a thread asks for, make in the
checkout as any edit: it is reviewed in the session's own review, and the CL's review shows it once it is
amended into the CL's commit and the command is run again. A change to propose without making it goes in
the reply as a suggested change (a fenced `suggestion` block, which **Suggest** in the box writes).

## In Cursor

```bash
python3 ~/.claude/skills/redpen/code/cursor.py
```

The script writes each file this thread edited, with its baseline, into Cursor as Cursor's own inline
diffs, with Keep and Undo. Then tell the user to reload the Cursor window that holds the files (Command
Palette → "Developer: Reload Window"), and pass on what the script printed: which workspace got how
many files, and any skips. `--workspace <id>` picks the workspace, `--session <id>` another session,
`--clear` takes every such diff away.
