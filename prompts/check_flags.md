Your step: check whether `text` can be split at all. Write no claims.

Fields: `missing` = the conditions that are not given. `assumed_frame` = the frame you assume, if you go on with one. `claims` = the conflicting claims in order of appearance. `decision` = proceed, proceed_assumed (go on under the assumed frame) or stop_ask (stop and ask the person). If `text` is empty, no flag applies.

From the skill (copied, not edited):

Before writing any claim, check that the input can be split at all. Raise these flags at the top of the output, before the split. Raise them only when found; when none applies, say nothing.

- **Frame missing**: the item states a figure, rating, or claim whose meaning depends on conditions it does not give (test protocol, conditions, population, time window, who measured). Name what is missing. Then either split under an assumed frame, marked "assumed", or stop if no frame is reasonable. Never silently pick a reading: a sentence cut before its quilting point has no IS yet. Example: "EV-mode range: 98 km" with no protocol, temperature, or speed.
- **Modality mismatch**: the item claims a stronger modality than its grounds allow: a forecast or promise worded as a guarantee or an impossibility ("never", "always", "guaranteed"). Name the modality claimed and the one the grounds support. Example: "It will never happen again" after it happened: the event made it contingent; the sentence claims it is impossible; it can only be a promise.
- **Internal contradiction**: one source states claims about the same thing that cannot all stand, and does not say which one replaces which. The typical pattern: claim A early on, claim B later contradicts it, then claim C shifts the implication so A and B no longer matter, and so on. The text keeps re-quilting its meaning and never settles. List the claims in order of appearance, with where each appears and its status:

  | # | Claim | Where | Relation to earlier claims | Status |
  |---|---|---|---|---|
  | A | ... | ... | first | contradicted by B / superseded by C / standing |

  Status is one of: **standing**, **contradicted** (a later claim conflicts and the text leaves both), **superseded** (a later claim makes it redundant or changes its implication). Then say which claim, if any, the text finally rests on. Split only that claim; if none clearly wins, split nothing and ask which one is meant. Example: a car page gives "EV range: 98 km" in a spec block and "66–93 km" in its benefits section.
  Not a flag (the nearest neighbour): a text that states A in order to correct it and marks the correction ("contrary to popular belief", "this was revised"). That is argument, not contradiction. The danger is the unmarked case: a reader, or a retriever pulling one chunk, takes A in isolation as the source's position.

Read what the words claim first. Ask about intention (why that word is there) second, and only if it is needed.
