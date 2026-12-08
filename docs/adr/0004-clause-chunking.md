# ADR 0004: Structure-aware clause chunking

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

Retrieval (Phase 3) and cited answers (Phase 4) work on chunks. For leases the natural unit is the
clause: "13. Charges for Late Payments" is what a renter asks about and what a citation should point
to. Fixed-size windows cut clauses in half and mix unrelated terms in one chunk.

The design was driven by four real model leases (HUD-90105-A, FTC/consumer.gov, HUD-92236 and a
Salina, KS city form). They disagree on almost every surface cue, so no single cue is reliable:

| Cue | Where it fails |
|---|---|
| Bold headings | HUD-92236 has no bold text at all |
| Any line starting "N." | Nested lists restart at "1." inside clauses (HUD-92236 clause 8) |
| Indentation | HUD-92236 indents clauses 18 and 25 by 30 pt more than the others; nested lists sit at exactly the clause indentation |
| Title on the marker line | FTC puts "1." and "RENT:" on separate lines; Salina's sections have no titles |

## Decisions

1. **Our own rule-based chunker, on PyMuPDF 1.x layout data.** It needs no ML model or new
   dependency. Every decision can be explained and tested, and it runs in milliseconds. PyMuPDF 2.x's
   layout model stays an option if Phase 5 measurements show the rules fall short.
2. **Page text is built from layout lines.** Extraction now uses `get_text("dict")`. Each `TextLine`
   records its offset in the page text, its bold state and bold prefix, its font size and position.
   Chunk offsets are therefore exact by construction.
3. **Clause boundaries come from the numbering sequence.** A marker ("13.", "SECTION 2", "ARTICLE IV")
   starts a clause only if:
   - the first clause is 1;
   - the style matches clause 1's;
   - the number is the previous + 1, or the previous + 2 (one missing number, as in HUD-92236) when
     the line also aligns with clause 1;
   - it doesn't continue a nested list.

   Nested lists are tracked from their "1.". When a number continues both the clause sequence and the
   nested list, indentation decides, but only if the difference exceeds 6 pt; a tie goes to the clause.
4. **Titles from several cues, most specific first:** a bold marker line; a bold lead-in; an ALL-CAPS
   lead-in; a short "Label:" lead-in; a Title-Case "Label." lead-in; a heading-like next line when the
   marker stands alone. Titles are capped at 80 characters and 12 words, and colon or period lead-ins
   that start like a sentence ("The…", "If…") are rejected.
5. **Headers and footers** are lines in the top or bottom 12% of the page whose digit-normalised text
   repeats on at least half the pages. They are excluded from chunk text but kept in the stored page
   text. Guarantee: a chunk's text equals its page range with furniture lines removed (checked by
   `assert_provenance` in every chunking test).
6. **Size:** at most 2,000 characters. A longer clause is split at sub-items ("(a)", "4.2"), then at
   lines, and each part keeps the clause's number and title. **No overlap** between parts: since parts
   align with sub-items and carry their clause context, overlap would only duplicate text and blur
   citations. Phase 5 can measure whether it helps retrieval.
7. **Fallbacks are visible.** Text before clause 1 becomes a `preamble` chunk. A document with no
   detectable clauses is split by size into `text` chunks, with a `no_clause_structure` warning.
8. **Chunking runs at upload**, in the same transaction as the document. `documents.chunker_version`
   (currently `clause-v1`) records which algorithm produced the chunks, so documents can be re-chunked
   from their stored PDFs when the algorithm changes.
9. **Golden tests on real leases.** The three federal leases are public domain (17 U.S.C. § 105) and
   committed as fixtures. Their expected clause numbers and titles were checked against the documents
   themselves. The Salina form is used for manual checks only, because municipal copyright status
   varies.

## Consequences and known limitations

- A nested list at the **same** indentation as the clauses, long enough to reach the next clause
  number, would be read as that clause. No layout cue can tell them apart.
- Signature blocks and attachments after the last clause are part of that clause's chunk(s).
- Two-column layouts are not handled specially.
- Lettered top-level clauses ("A.", "B.") aren't recognised as clauses; such leases fall back to
  size-based `text` chunks with a warning.
- Headers that appear on fewer than half the pages (for example, only on pages 1–2) stay in the text.
