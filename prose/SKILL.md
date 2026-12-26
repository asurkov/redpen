---
name: docdiff
description: "Show a repo's uncommitted Markdown changes (or changes since a given commit, or between two commits such as a PR) rendered, each changed doc with its additions and deletions marked on the text, on redpen's review page in the built-in browser. ReSpec specs (an index.html with a respecConfig and its includes) are rendered and diffed too. Use when the user invokes /docdiff, asks to see doc changes or proposed wording rendered \"on the text\", wants an htmldiff-style view of .md edits, or wants the rendered diff of a spec PR (e.g. a WICG/webmonetization PR whose pr-preview Diff is empty), or how a Google Doc differs from its Markdown before a /gdocsync push."
argument-hint: "[repo path] [base revision] [head revision | PR] [paths…]"
---

# docdiff

A repo's doc changes, rendered, on redpen's review page: `/docdiff` picks the review from its arguments
and runs `~/.claude/skills/redpen/code/review.py`. From the page on, redpen's skill holds
(`~/.claude/skills/redpen/SKILL.md`): opening the URL, `review.py --wait` kept running for the comments
made on it, `--answer` under each.

The page lays such a review out as a doc to read (the doc page): one bar over the doc, with **Before**,
**Diff** and **After** (the doc as it was, with its changes marked, as it is now), the current change's
place among those that wait, and **Copy** (the doc's path, its Markdown or formatted text, its link on
GitHub or to its Google Doc). An accepted change reads as the doc does now, a bar in the margin (one
edited since says so, with **Show since** for the newer edit alone); the
current change has **Accept**, **Revise** and **Copy source** under it. The bar's
name, the doc's title, lists the review's docs, and under them those the session wrote beside it (an
issue drafted for the PR, say), each opened on the session's own page.

## Arguments

Read them from the invocation, in any order:

- a directory → the repo (default: the current working directory's repo). For the WM docs, that is
  `~/projects/webmonetization/docs` or `~/projects/webmonetization/wm-design-docs`.
- a revision (`HEAD~1`, a hash, a branch) → the base. Default `HEAD`. A second revision → the head.
- a PR (URL, `owner/repo#N`, or `N` for the origin remote's) → base and head from the PR (below).
- file paths → limit to those (`--scope`), relative to the folder the command runs in.

## Which review

- **The work tree's docs against a commit** (no second revision, no PR):

  ```bash
  python3 ~/.claude/skills/redpen/code/review.py --git <repo> --base <rev> --docs [--scope <path>…]
  ```

- **Two revisions:** the same with `--head <rev>`.
- **A PR:** fetched into a clone as redpen's skill says ("A review of two revisions (a PR)"), then
  `--git "$clone" --base $base --head $head --pr <owner>/<repo>#<N> --docs`. The user's comments on it are
  drafts for GitHub, which they push from the page as their pending review.
- **A repo's docs against their Google Docs** (gdocsync's mapped docs):

  ```bash
  python3 -I ~/.claude/skills/gdocsync/gdocsync.py --repo <repo> browse
  ```

  It exports every mapped doc and prints two pages, "my edits → committed" and "committed → Google
  Docs": what a push would change in each Google Doc is the second.

Each prints what it shows, then the page's address, `http://127.0.0.1:7878/code/s/…/` (`browse`, each
after its label). With "The review shows 0 files", there is nothing to show: say so and stop. Otherwise
open the address as redpen's skill says, and tell the user the files and change counts in a line or two.

## Proposing wording with it

When proposing edits to docs, apply them to the real files (uncommitted), open the work tree's review,
and let the user review the rendered page; Revise under a change asks for another wording, or asks you to take the edit back: the page has no Reject. Never commit or stage as part of this
skill.

## Older reviews

`~/.docdiff/<name>/` keeps the reviews of docdiff's own page, which redpen no longer has: their data, with
no page to open. `~/.docdiff/clones/` holds the clones of PRs the code page's PR reviews read.

## Limits

- Needs `pandoc` (`brew install pandoc`), and for specs the built-in browser.
