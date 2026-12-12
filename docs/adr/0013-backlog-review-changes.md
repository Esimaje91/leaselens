# ADR 0013: Changes from the post-build backlog review

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

After Phase 7 every deferred item in `docs/backlog.md` was decided: do now, defer with a reason,
or drop. This ADR records the design choices behind the items done now. The re-measured numbers
are in ADRs 0009 and 0010.

## Decisions

1. **Re-processing stored documents** (`python -m leaselens.reprocess --all | <ids>`). Extraction
   fixes (filled forms, abbreviations) used to reach only documents uploaded after the fix.
   Re-processing reads the stored PDF and rebuilds pages, chunks and embeddings in place, so the
   document keeps its id and its URL. It also deletes the document's analysis, which was computed
   from the old text and whose citations point at old offsets. Question history is kept, because
   each saved answer holds its own copy of the cited text.
2. **Leftover blanks after a filled value are dropped.** On a filled form, `ALL ______` read as
   still blank. Underscores right after a value written into a blank (only spaces between) are
   removed. A blank after other words stays, because it may be a separate field. The rule works
   within one line only, so a blank on a line of its own (HUD preamble, "15th ________ day") still
   shows.
3. **Highlights follow page rotation.** Rectangles are mapped through the page's rotation matrix.
   Crop-box offsets need nothing, because PyMuPDF's text coordinates are already relative to the
   crop box (tested).
4. **How `partially` questions are scored.** Such a question is answered correctly if a gold clause
   is cited, whether the model says "answered" or "not fully covered". Saying "not fully covered"
   is honest for a question the lease only partly answers. A false abstention is abstaining without
   citing anything.
5. **Question history is saved per lease** (`questions` table: the question and the full answer
   as JSON). The Ask tab shows it on opening, and it can be cleared. It is deleted with the lease.
   Failed questions are not saved. Storing the answer, not re-asking, means a later model or prompt
   change never rewrites what the user was told.
6. **Review flags, redesigned (`analysis-v3`).** In ADR 0010, 13 of 19 flags misled. Most of them
   paraphrased a clause too strongly. The new design leaves the model little room to paraphrase:
   - only two categories: a deadline, fee or penalty **for the tenant**, and a blank **still
     empty**;
   - each flag cites one sentence and gives a **quote** from it. Code finds the quote in that
     sentence, tolerating only case, spacing, curly versus straight quotes and dashes, blank length
     and a final full stop. The flag shows the lease's own wording, not the model's copy;
   - code checks that the quote shows its category (an unfilled `___`, or deadline or charge
     wording), that a deadline isn't the landlord's, and that the model's own words (a topic of
     at most 8 words and a question) carry no legal conclusion and no figure missing from the
     sentence;
   - there is no free-text "reason", which is where the overstatements were.

   Analyses stored by older prompts are not served (their format differs); they are re-run on the
   next request. **Keep-or-drop rule, fixed before labelling:** flags are shown only if at most 1
   of ~15 owner-labelled flags is *misleading* and at least half are *useful*; otherwise flags
   are removed.

### Result of the flag labels

The owner labelled 15 of the 41 new flags (`evals/labels/flags-v3.toml`, sampled with a seed and
stratified by lease): **15 supported, 15 useful, 0 misleading** (the first design: 13 of 19
misleading). The rule passes, so **flags are shown** in the Summary tab, under "Deadlines and blanks
to check", each with the lease's own words and a question to ask.

One labelled flag (item-001) quoted a landlord's duty, "LANDLORD agrees to give 30 days written
notice of any such adjustment", as a tenant deadline: the model's `who_must_act` was wrong. The
same flag appeared on four leases. A code check now drops deadline flags whose quote has the
landlord undertaking to give, provide, refund, repair (and similar) something; it drops exactly
those four of the 41 and nothing else. "The Landlord may charge a late fee" is not matched (that
is the tenant's cost). The rule would pass even counting item-001 as misleading. Results version:
`analysis-v3.1`.

Limits: one labeller, 15 flags, three base leases. Must-flag recall fell from 11/12 to 3/12,
because the redesign no longer flags one-sided terms (ADR 0010, re-measure).

## Consequences

- Fixing extraction now needs one command to reach existing documents. After that command,
  analyses must be re-run (the app offers it).
- Flags can now only point at a deadline, fee or blank. They can no longer say a clause is
  one-sided or unusual. That cost is deliberate: the dropped categories were the ones that misled.
