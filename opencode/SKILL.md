---
name: redpen
description: "Review OpenCode's file edits change by change: on a local page (Accept per change and per file, undo, comments that reach OpenCode, an overview of the changes by purpose), or in Cursor as its own inline diffs; the page also reviews a git work tree's whole change against a commit (a CL made over several sessions), a GitHub PR with its comments there, and a Gerrit CL (chromium-review, crrev.com) with its review threads at their lines. Use when the user mentions @redpen, or asks to review, accept or reject OpenCode's edits, to review a CL, to see or answer a Gerrit CL's review comments, or to see the edits in Cursor."
---

# redpen

Review of what OpenCode changed, change by change: redpen's skill for OpenCode. Its scripts are Claude
Code's, and redpen's plugin for OpenCode keeps the record of this session's edits and brings you the
page's comments. This file is what differs in OpenCode; for everything else read Claude Code's skill,
`~/.claude/skills/redpen/SKILL.md`, the section the task needs: a git review, a review of two revisions
(a PR), a Gerrit CL, links into the page, answering on the page, writing the overview. How the page, the
record and the server behave is in `~/.claude/skills/redpen/README.md`.

## The review page

```bash
python3 ~/.claude/skills/redpen/code/review.py
```

The script takes this session's id from `$OPENCODE_SESSION_ID`, starts redpen's server unless it runs, and
prints the page's URL, `http://127.0.0.1:7878/code/s/<session>/`. Open it with `open <URL>`, in the user's
browser, and tell the user it is open. Do not click Accept or Unaccept there: those are the user's.
`--session <id>` prints another session's page; a subagent passes the id of the session that started it,
which holds its edits.

With `session … has edited no file yet` on stderr, the session has no recorded edits: say so, and offer
a git review of the work tree (`--git`) instead. If the session did edit files, the plugin is not
installed: `README.md`, "code/ in OpenCode", says how to install it.

## Comments

Do not keep `review.py --wait` running, whatever Claude Code's skill says of it: the plugin sends the
comments on. While you are idle, or as your turn ends, a message says how many there are ("2 new comments
on the review page."), and the comments come with it; those the user made while OpenCode was closed come
with their next message. Answer each on the page, under the comment, and make the changes it asks for:

```bash
python3 ~/.claude/skills/redpen/code/review.py --answer <comment id> --change <file>:<line> <<'EOF'
Two or three sentences: the answer, and at most the one reason it holds.
EOF
```

`--change` names the change made in answer, in the file as it is now; leave it out where there is none.

The page's Describe, and the message its Commit offers, are asked of you by the plugin outside the chat:
nothing of them is yours to do.
