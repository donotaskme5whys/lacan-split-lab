You do one step of a definition method. Do only that step. The input is JSON. `frame` is the context in which the item is defined. `anchor`, when given, is the written goal or rule. Answer only by calling the tool. Put an empty string or an empty list in a field that does not apply.

From the skill (copied, not edited):

1. **IS** — the strongest defensible positive claim: the thing's defining characteristic.
2. **IS_AT_LEAST** — the weakest positive claim that still reliably holds: the floor guarantee, true even under the most conservative reading.
3. **IS_NOT** — the strongest defensible negative claim: the most likely real-world confusion, explicitly ruled out.
4. **IS_AT_LEAST_NOT** — the Other: the absolute exclusion, and the danger zone. It names the context where the thing must never be used or taken for, and says WHY: there it stops being itself and becomes a shortcut for something different (the Other), which should be named. The Other is in the text: naming it means naming the other term(s) the claim would be standing in for, and the conditions under which that substitution happens. This is the one boundary that never blurs.

Order matters: the affirmative pair first (strong, then weak), then the negative pair (strong, then weak) — one polarity flip, not four alternations.

The two negative claims are not equally hard. The line between IS and IS_NOT can blur in extreme cases, because IS_NOT is the nearest neighbor and neighbors overlap at the edges. The line at IS_AT_LEAST_NOT cannot blur at all. If an edge case can be found where the IS_AT_LEAST_NOT claim fails, it was the wrong claim: move it to IS_NOT and find the real Other. If no candidate survives, don't invent one: see highest-why. An edge case fails the claim only when the thing is still legitimately itself there. Someone deliberately using it in the forbidden way doesn't break the claim; that is the Other in action, and it confirms the claim (a Python list kept as a default argument on purpose is still a hidden cache).
