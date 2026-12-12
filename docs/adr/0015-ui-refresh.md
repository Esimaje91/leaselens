# ADR 0015: UI refresh from the UX Pilot designs

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

The owner had UX Pilot design the app from a brief that restated the house rules: the two voices,
a cool WCAG-checked palette, no gradients, no "AI" decoration. Most of the designs fit the app as
it is. A few parts drew things the app can't truthfully show. This ADR records what was built,
what was changed, and what was deferred.

## Decisions

1. **Every highlight says where it came from.** A banner above the PDF reads, for example,
   "Highlighted from your summary: Late fees, clause 5, page 2" or "Jumped to: clause 4, Rent,
   page 2", with Clear. The show function carries this label (`ShowFn`). While an answer streams,
   the PDF follows its latest source ("Latest source in the answer…").
2. **PDF toolbar:** the way back ("All leases"), the file name, the page in view with
   previous/next and a page box (tracked with an IntersectionObserver), and zoom.
3. **Summary tab:**
   - when it was summarised, and "from all N pages" only if the whole lease was read
     (`AnalysisResult.read_whole_lease`; long leases look terms up in excerpts);
   - status tiles counting the key terms;
   - a link to the "N things to check before you sign", and "Show all sentences";
   - "Not in the lease" cards say "No sentence to show", adding "LeaseLens checked all N pages"
     only under the same condition.
4. **A running summary shows its real steps.** The analysis is two stages: one request for the
   key terms, then the clauses in groups. So the checklist has those two steps, with a segmented
   bar over the groups.
   - **Key terms are saved as soon as they exist** (`result` while `running`, flags empty) and
     can be read while the clauses are checked.
   - Time left is shown only once a group is done: an estimate from the server's stage start time
     (`progress.stage_started_at`), labelled "roughly".
   - **Stop** (`DELETE /documents/{id}/analysis`) removes the row. The run stops before its next
     step: a request already sent to the model finishes first and is discarded.
5. **Ask tab:**
   - answer cards with the verdict, a "The lease says" label, chips, Sources and actions, and
     "Read the N-page lease in X s";
   - earlier visits fold to one line per day;
   - "Answered as … Change" puts the reading in the box, to be asked on its own;
   - stopped and failed cards;
   - the next question can be typed while an answer is written;
   - an empty state with arrow-key suggestions;
   - "Notes stay on this computer".
   - **When the local AI is down, asking is paused** in the box and the banner offers "How to
     start it" and "Check again". The health state is shared (`HealthProvider`).
6. **Clauses tab:** a filter, one row per clause (parts joined), the first words when a clause
   has no title, and three badges. "Has a blank" comes from the text, "Unclear" from the summary's
   unclear terms, and "In view" from the PDF.
7. **Header and footer:** the tagline "Your lease, explained in plain words", a "Files stay on
   this computer" badge, the dark theme as a switch, and the footer now names tenant rights
   groups and legal aid.

## Changed from the designs

- **"Page 6 of 14" while a question is read:** not built. The model's progress through the
  prompt isn't observable, so a page counter would be invented. Elapsed seconds and the true note
  "The first question on a lease takes a little longer" are shown instead.
- **"Key terms 3 of 13 ready, filling in as clauses are checked":** the terms arrive together
  after the first step, so that is what is shown.
- **Pulsing "checking" dots and spinners:** replaced by static text (motion rule).
- **The Popover-style chip preview** stays fixed-positioned (ADR 0014).

## Deferred (backlog)

- A headline sentence ("A 12-month lease at $1,850 a month…"): new model-written text that
  would need citations, figure checks and evaluation.
- Selecting a sentence in the PDF to ask about it: needs a selectable text layer and mapping the
  selection to lease offsets.
- The phone layout (backlog 21).
- Search inside the PDF.

Every new colour pair was checked against WCAG 2.2 AA in both themes. The lowest text pair is
stated-on-stated-soft in the light theme, at 5.6:1.
