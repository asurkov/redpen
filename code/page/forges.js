// The places a review's threads come from and its drafts go to, each a plug-in of the one thread the page
// draws (threadBox() in editor.js): what the page says and does of one that the others have otherwise is
// here, and nowhere else is one asked for by its name. A thread says what can be done to it by its own
// flags, which its place sets on the server (canSettle, canReply, note; class Forge in plugins/revisions.py,
// the server's half of a forge, and plugins/gdocs.py). Another forge is one more here and one more there.
//
// Of every place, a default under each (place()): name; at, the word before it in "Open on GitHub", "Open in
// Google Docs"; who(author), how one who wrote there is called; settling(thread), what settles a thread of its
// that can be settled from here, as buttons: [{label, title, resolved, word}], what each asks of the server
// (page.js's settle()); quickReplies, where a reply resolves its thread as it is posted (a CL's on Gerrit,
// whose reply box has Resolved to tick), the words of the replies that do, drafted at a click as Gerrit's own
// quick replies are.
// Of a forge, where a review's change is (by the review's delivery, review.py's Review.delivery()), and
// its comments are drafts for: change, what a change is called there, and version, one of its versions;
// takesReview, whether the drafts go as a
// review of their own, with its text, submitted from here (a PR's to GitHub as your pending review: Push,
// Submit), not each as a draft of its own that the user sends there (a CL's to Gerrit: Push, or by hand,
// each draft's own Copy); needsLines, whether it takes a comment on lines of its diff's hunks alone, any other
// going into the review's text; lineUrl(filesUrl, anchor, lines), where a file is among the change's files
// there (the listing's prFilesUrl, the file's prAnchor), at lines of it, [L, the base's, or R, the head's,
// first, last], as its line_url() on the server makes it.
// And its words: send, how a draft leaves here, submitted, how a review does there; pushTitle, what Push does,
// pushNeeds, what it needs where the server cannot (the listing's canPush), and byHand, how the drafts are
// then posted; heldIn and holding, where a pushed draft waits, as a place and as what has it, pushed(inText),
// that it does, and thenWay, the toast's way there; copiesAll, whether Copy N drafts stands in Push's place
// where it cannot: a PR's review takes them all as one text in its body, while a CL's replies are posted each
// in its own thread, which a draft's own Copy serves, and one text of them all pasted in the CL's Reply would
// answer no thread; readyTitle, what becomes of a draft that is the user's to send, accepted or written by
// them; goes(inText), what becomes of a draft (inText as goesWords() in editor.js takes it); ranged, how lines
// are picked there for a suggestion on several; settled(resolved, word), what a settling did: {said, undo: the
// word of the way back, where there is one}.
const place = own => ({ at: 'on', who: author => author, settling: () => [], quickReplies: [], ...own });

export const forges = {
  github: place({
    name: 'GitHub', change: 'PR', version: 'push', takesReview: true, needsLines: true, copiesAll: true, send: 'push', submitted: 'submitted',
    who: author => `@${author}`,
    lineUrl: (filesUrl, anchor, [side, start, end] = []) => `${filesUrl}#${anchor}${side ? `${side}${start}${end > start ? `-${side}${end}` : ''}` : ''}`,
    heldIn: 'in your pending review on GitHub', holding: 'your pending review on GitHub has', thenWay: 'Submit it there ↗',
    pushTitle: 'Send your comments to the PR as your pending review, which GitHub shows you alone until you submit it there',
    pushNeeds: 'Push, which sends them as your pending review, needs a GITHUB_TOKEN in the environment of redpen\'s server',
    byHand: 'To post the review by hand, copy its text and its comments together with Copy text + drafts above, each draft with the link to its thread or its lines, and post them on the PR.',
    pushed: inText => `In your pending review${inText ? '\'s text' : ''} on GitHub: submit it there`,
    goes: inText => `A draft until Push sends it to your pending review on GitHub${!inText ? ''
      : `, in the review's text: ${inText === 'lines' ? 'no hunk of the PR\'s diff has these lines' : 'it is on no lines of the PR\'s diff'}`}`,
    readyTitle: 'Yours, as it reads: Push sends it to your pending review on GitHub',
    ranged: 'drag over their numbers',
    settling: ({ isResolved }) => [{ label: isResolved ? 'Reopen' : 'Resolve', resolved: !isResolved, title: `${isResolved ? 'Reopen' : 'Resolve'} the conversation on GitHub` }],
    settled: resolved => ({ said: resolved ? 'Resolved on GitHub' : 'Reopened on GitHub', undo: resolved ? 'Reopen' : null }),
  }),
  gerrit: place({
    name: 'Gerrit', change: 'CL', version: 'patch set', takesReview: false, needsLines: false, copiesAll: false, send: 'post', submitted: 'sent',
    // At the first of the lines, the base's with a b before it.
    lineUrl: (filesUrl, anchor, [side, start] = []) => `${filesUrl}/${anchor}${side ? `#${side === 'L' ? 'b' : ''}${start}` : ''}`,
    heldIn: 'among your drafts on Gerrit', holding: 'your drafts on Gerrit have', thenWay: 'Send them there ↗',
    pushTitle: 'Save your comments on the CL as drafts of yours, which Gerrit shows you alone until you send them there (Reply)',
    pushNeeds: 'Push, which saves them as your drafts on the CL, is parked: it needs REDPEN_GERRIT_PUSH in the environment of redpen\'s server, and depot_tools\' sign-in to Gerrit (git-credential-luci)',
    byHand: 'To post them by hand, copy each with its own Copy and paste it in its thread or at its lines on Gerrit.',
    pushed: () => 'Among your drafts on Gerrit: send them there (Reply)',
    // On no line there: made on lines an older patch set had, which the CL has no more.
    goes: inText => (inText === 'lines' ? 'A draft for Gerrit until you post it there: the CL has these lines no more, so Push leaves it; copy it into your Reply'
      : 'A draft for Gerrit until you post it there: Push saves it among your drafts on the CL, Copy takes it'),
    readyTitle: 'Yours to post on Gerrit, which redpen does not do: Copy & open takes it there. Once Gerrit shows it, the page takes it off the drafts as it reads the CL again',
    ranged: 'select them',
    quickReplies: ['Ack', 'Done'],
    // None on a resolved one, nor beside a draft of a reply, whose own Resolved says it.
    settling: ({ isResolved, replied }) => (isResolved || replied ? [] : forges.gerrit.quickReplies.map(word => (
      { label: word, word, resolved: true, title: `Draft "${word}", which resolves the thread once you post it on Gerrit` }))),
    settled: (resolved, word) => ({ said: resolved ? `Resolved here with "${word || 'Done'}", a draft: post it on Gerrit with Resolved ticked` : 'Reopened here, a draft: post it on Gerrit with Resolved unticked' }),
  }),
  gdocs: place({ name: 'Google Docs', at: 'in' }),
};

// The forge a review's comments are drafts for; none for a review whose comments reach the agent.
export const forgeOf = delivery => (forges[delivery]?.change ? forges[delivery] : undefined);

// The place a thread is from, or a draft is for (thread.origin, thread.goesTo: its name).
export const placeOf = thread => Object.values(forges).find(({ name }) => name === (thread.origin || thread.goesTo));
