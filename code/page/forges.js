// The forges a review's change may be on, by the review's delivery (review.py's Review.delivery()): what
// each is called, what a change is called there, and how the review's drafts get there: pushes, a PR's to
// GitHub as your pending review, which you submit there (Push, Submit); a CL's to Gerrit by hand alone,
// copied out (Copy drafts). The page says of both what it says of one, in these words.
export const forges = {
  github: { name: 'GitHub', change: 'PR', pushes: true },
  gerrit: { name: 'Gerrit', change: 'CL', pushes: false },
};

// The forge a review's comments are drafts for; none for a review whose comments reach the agent.
export const forgeOf = delivery => forges[delivery];
