// The places a review's threads come from and its drafts go to, each a plug-in of the one thread the page
// draws (threadBox() in editor.js): what the page says and does of one that the others have otherwise is
// here, and nowhere else is one asked for by its name. A thread says what can be done to it by its own
// flags, which its place sets on the server (canSettle, canReply, note; plugins/revisions.py, plugins/gdocs.py).
//
// Of every place: name; at, the word before it in "Open on GitHub", "Open in Google Docs"; who(author),
// how one who wrote there is called.
// Of a forge, where a review's change is (by the review's delivery, review.py's Review.delivery()), and
// its comments are drafts for: change, what a change is called there; pushes, whether the drafts go as a
// review of their own, with its text, submitted from here (a PR's to GitHub as your pending review: Push,
// Submit) or each as a draft of its own that the user sends there (a CL's to Gerrit: Push, or by hand,
// each draft's own Copy); held, where a pushed draft waits, pushTitle, what Push does, pushNeeds, what it
// needs where the server cannot (the listing's canPush), and thenWay, the toast's way there after it; copiesAll,
// whether Copy N drafts stands in Push's place where it cannot: a PR's review takes them all as one text
// in its body, while a CL's replies are posted each in its own thread, which a draft's own Copy serves,
// and one text of them all pasted in the CL's Reply would answer no thread; send, sent and
// submitted, the words for that; ready, the state of a draft that is the user's to send, accepted or
// written by them, or one that resolves its thread, and readyTitle, what becomes of it; goes(inText),
// what becomes of a draft (inText as goesWords() in editor.js takes it); ranged, how lines are picked there
// for a suggestion on several; settleTitle(isResolved), what Resolve or Reopen on a thread does, and
// settled(resolved, word), what it did: {said, undo: the word of the way back, where there is one};
// quickReplies, where a reply resolves its thread as it is posted (a CL's on Gerrit, whose reply box has
// Resolved to tick), the words of the replies that do, drafted at a click as Gerrit's own quick replies are.
export const forges = {
  github: {
    name: 'GitHub', change: 'PR', at: 'on', pushes: true, copiesAll: true, send: 'push', sent: 'pushed', submitted: 'submitted',
    who: author => `@${author}`,
    held: 'your pending review on GitHub', thenWay: 'Submit it there ↗',
    pushTitle: 'Send your comments to the PR as your pending review, which GitHub shows you alone until you submit it there',
    pushNeeds: 'Push, which sends them as your pending review, needs a GITHUB_TOKEN in the environment of redpen\'s server',
    pushed: inText => `In your pending review${inText ? '\'s text' : ''} on GitHub: submit it there`,
    goes: inText => `A draft until Push sends it to your pending review on GitHub${!inText ? ''
      : `, in the review's text: ${inText === 'lines' ? 'no hunk of the PR\'s diff has these lines' : 'it is on no lines of the PR\'s diff'}`}`,
    ready: 'Not pushed yet', readyTitle: 'Yours, as it reads: Push sends it to your pending review on GitHub',
    ranged: 'drag over their numbers',
    settleTitle: isResolved => `${isResolved ? 'Reopen' : 'Resolve'} the conversation on GitHub`,
    settled: resolved => ({ said: resolved ? 'Resolved on GitHub' : 'Reopened on GitHub', undo: resolved ? 'Reopen' : null }),
  },
  gerrit: {
    name: 'Gerrit', change: 'CL', at: 'on', pushes: false, copiesAll: false, send: 'post', sent: 'posted', submitted: 'sent',
    who: author => author,
    held: 'your drafts on Gerrit', thenWay: 'Send them there ↗',
    pushTitle: 'Save your comments on the CL as drafts of yours, which Gerrit shows you alone until you send them there (Reply)',
    pushNeeds: 'Push, which saves them as your drafts on the CL, is parked: it needs REDPEN_GERRIT_PUSH in the environment of redpen\'s server, and depot_tools\' sign-in to Gerrit (git-credential-luci)',
    pushed: () => 'Among your drafts on Gerrit: send them there (Reply)',
    goes: () => 'A draft for Gerrit until you post it there: Push saves it among your drafts on the CL, Copy takes it',
    ready: 'Not posted yet',
    readyTitle: 'Yours to post on Gerrit, which redpen does not do: Copy & open takes it there. Once Gerrit shows it, the page takes it off the drafts as it reads the CL again',
    ranged: 'select them',
    quickReplies: ['Ack', 'Done'],
    settleTitle: isResolved => `Draft the reply that ${isResolved ? 'reopens' : 'resolves'} the thread, to post on Gerrit`,
    settled: (resolved, word) => ({ said: resolved ? `Resolved here with "${word || 'Done'}", a draft: post it on Gerrit with Resolved ticked` : 'Reopened here, a draft: post it on Gerrit with Resolved unticked' }),
  },
  gdocs: { name: 'Google Docs', at: 'in', who: author => author },
};

// The forge a review's comments are drafts for; none for a review whose comments reach the agent.
export const forgeOf = delivery => (forges[delivery]?.change ? forges[delivery] : undefined);

// The place a thread is from, or a draft is for (thread.origin, thread.goesTo: its name).
export const placeOf = thread => Object.values(forges).find(place => place.name === (thread.origin || thread.goesTo));
