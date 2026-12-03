# CLAUDE.md

For work on redpen itself. What it is and how its parts fit: `README.md`. What each part does, as its
user sees it: `SKILL.md` (`code/`) and `prose/SKILL.md` (docdiff; `~/.claude/skills/docdiff` is a link to
`prose/`).

## The live server runs this tree

`base/server.py`, on 127.0.0.1:7878, runs `code/` and `prose/` as they are on disk and loads a changed
file at the next request, so an edit here is live at once in every review open there. Only a change to
`base/server.py` itself needs `python3 -I base/server.py --restart`.

- The reviews under `~/.docdiff/<name>/` and `~/.redpen/code/<session>/` are the user's, with drafts not
  posted yet: never rebuild, edit or post from one to check a change. Check it on a copy, on a port of
  its own, then stop that server and delete the copy:
  ```bash
  H=~/redpen-<name>-home; mkdir -p $H && cp -R ~/.docdiff/<review> $H/ && rm -f $H/<review>/watcher
  # in $H/<review>/.run.json: "out" to that copy, "port" to 7879
  DOCDIFF_HOME=$H python3 -I base/server.py --serve --port 7879
  ```
- Scratch goes under `~` (`~/redpen-<name>`), not the system's temporary folder, whose files `code/`
  leaves out of a review.
- A page is looked at in a new tab of the built-in browser, the real page, not a jsdom render; the tab
  is closed after, and the pane too if it was closed before.

## Tests

```bash
python3 -m unittest discover -s prose/tests
python3 -m unittest discover -s code/tests
claude plugin test code/mod
```

The suites of each part a change touches pass, and a change to a page is also seen working on a scratch
copy, before it counts as done.

## Git

- Other sessions edit this tree at the same time, so `git status` mixes their uncommitted work with
  yours. Before calling a change yours, run `git log -3` and diff against that HEAD. Stage only your files,
  or your hunks (`git apply --cached` of your patch) where a file holds another session's edits too;
  never revert, stash or check out theirs. Pick hunks from a diff with context (plain `git diff`): with
  `-U0` and `git apply --unidiff-zero`, an added block lands on the wrong line once a hunk before it is
  left out.
- Commit from the shared index only behind a check in the same command, so that a commit another session
  made meanwhile is not undone by yours:
  `[ "$(git rev-parse HEAD)" = <the HEAD you checked> ] && [ "$(git diff --cached --name-only)" = "<your paths>" ] && git commit -m …`.
  Never commit through a temporary index (`GIT_INDEX_FILE`): the shared index keeps the files as they
  were, and the next plain commit from it reverts yours.
- A change done and verified is committed to `main` and pushed without asking; the reply names its hash
  and subject. Amend, rebase, reset, revert, force-push, branch and tag still ask first.
- The subject is the message: `<part>: ` (`code`, `prose`, `base`, `codex`), then what now behaves
  differently, as one sentence. No attribution line.
- What a change does for the user goes into its part's SKILL.md (and `README.md` where that describes
  it) in the same commit.

## Code

- Comments are prose, in the file's own voice: why it is so, and what a reader needs to know. Names are
  telling: an adjective and a clear head noun.
- JavaScript `const` locals in camelCase; shell scripts keep `_`-prefixed private functions at the end.
