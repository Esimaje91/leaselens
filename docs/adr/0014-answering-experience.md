# ADR 0014: The answering experience: streaming, follow-ups, citations, ratings, dark theme

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

A whole-lease answer from the local model takes tens of seconds (median 10.9 s on the dev set,
slowest tenth over 22.8 s). Until now the page showed "Reading the lease…" until the full answer
arrived. Modern AI assistants feel fast mostly because text appears as it is written and can be
stopped. Phase 8 makes the Ask tab work that way without weakening the project's core rule: every
claim about the lease cites the lease, and code checks the citations before anything is shown.

## Decisions

1. **Answers stream statement by statement, never word by word.**
   - `POST .../questions/stream` sends Server-Sent Events: `stage`, `status`, one `statement` per
     finished statement, then `done` with the saved entry (or `error`).
   - Ollama streams the forced-JSON reply token by token. `AnswerCollector` re-parses the growing
     reply with pydantic's partial-JSON mode, so no new dependency is needed. A statement counts
     as finished when the next one starts (or the list closes).
   - Only then are its citations looked up and checked (`ground_statement`, the same function the
     full answer uses), and only then is it sent.
   - Word-by-word display was rejected: half a sentence about a lease ("You may not…") can mislead
     before it is finished.
   - The final answer is still validated as a whole. Streamed statements equal the final ones
     (tested), and the browser replaces the streamed draft with the saved answer.
2. **One answering path.** `QuestionService.ask` consumes `ask_stream` to the end, so the plain
   endpoint, the stream and the evaluation harness cannot drift apart. Models that can't stream
   (the evaluation cache) yield their whole reply at once through the same path.
3. **Stop really stops the model.**
   - The browser aborts the request. Starlette cancels the response, which sets a `stop` flag; the
     answer generator polls it between pieces of the reply, or is closed if it is idle.
   - Closing the generator closes the HTTP stream to Ollama, and Ollama stops generating.
   - A stopped answer is not saved (like a failed one). What had arrived stays on screen, marked
     "Stopped".
4. **Follow-up questions are rewritten, then answered from the lease only.**
   - The browser sends up to 3 earlier exchanges of the current conversation (the question plus the
     answer's text).
   - One short model call (`qa/rewrite.py`) turns "and pets?" into a question that stands on its
     own. That question is answered exactly like any other. Earlier answers are never in the
     answering prompt, so they can't become evidence (tested).
   - A rewrite is shown ("Answered as: …") and stored as `asked_as`, so a wrong reading is visible.
     A question that already stands alone comes back unchanged and shows nothing extra. If the
     rewrite fails, the question is answered as typed, with a notice.
   - A conversation is what was asked since the page opened or since "New conversation". Saved
     history from earlier visits is shown but never sent: a question asked days later shouldn't
     be read in the light of an old one. "Ask again" reuses the context the question was first
     asked with.
5. **Citation chips.** Each verified "the lease says" statement ends with numbered chips, one
   number per cited sentence across the answer.
   - Hover or keyboard focus previews the quoted sentence; click highlights it in the PDF.
   - The preview is fixed-positioned, not a Popover API element: it isn't clipped by the scrolling
     panel either, and it doesn't depend on CSS anchor positioning, which not every browser has.
   - The full quotes are under a collapsed "Sources" list. Unverified statements and notices are
     never folded away.
6. **Ratings feed the evaluation set.**
   - Thumbs up/down, with an optional note on a thumbs-down, are stored with the saved answer
     (`questions.feedback`, `feedback_note`).
   - `python -m leaselens.evals feedback export` writes the thumbs-down answers to a git-ignored
     file (they are the user's own questions) as candidates. Each needs a gold clause chosen from
     the lease before it joins the dataset.
7. **Smaller changes.**
   - The analysis records its current step (`lease_analyses.progress`), and the Summary tab shows
     it with placeholder cards in the final layout. Progress is written in a separate database
     session, so the analysis' own session is never committed midway.
   - Uploads show their progress (XMLHttpRequest, because fetch can't report upload progress).
   - ⌘K / Ctrl+K opens the Ask tab with the cursor in the question box.
   - All three lease tabs stay mounted (hidden when inactive), so an answer being written or an
     analysis being polled carries on while another tab is open.
8. **Dark theme**, designed rather than inverted.
   - Raised surfaces are lighter than the page, the accent is lightened for dark grounds, and the
     PDF pages stay as printed.
   - It follows the system setting until the user chooses; the choice is kept in localStorage. A
     small script in `index.html` applies it before first paint, so the page never flashes light.
   - Text on the accent colour became a token (`on-accent`), because white text can't work on a
     light accent.

| Dark pair | Ratio | Needed |
|---|---|---|
| ink on surface / bg | 13.7 / 15.1 | 4.5 |
| muted on surface / bg | 7.3 / 8.1 | 4.5 |
| accent (links, focus ring) on surface / bg | 7.6 / 8.4 | 4.5 / 3 |
| on-accent on accent (buttons) | 8.7 | 4.5 |
| danger on surface / on danger-soft | 7.6 / 7.0 | 4.5 |
| stated / blank / unclear on surface | 9.0 / 8.4 / 8.4 | 4.5 |
| muted on absent-soft (chips, bubbles) | 6.1 | 4.5 |
| field (control borders) on surface | 4.4 | 3 |

## Measurements

**Time to the first statement** (`run streaming`, 20 dev questions, uncached, model warm, nothing
else using it):

| | Median | Slowest 10% from |
|---|---|---|
| First statement on screen | **2.3 s** | 3.2 s |
| Complete answer | 5.3 s | 9.6 s |

The wait before something useful appears is about 56% shorter. (Answers here are faster than
the harness's usual latency because consecutive questions on one lease reuse Ollama's processed
prompt.)

**Follow-ups** (`run followups`, 24 two-turn cases drafted by the assistant from the lease text, owner
review pending) and **standalone questions after an unrelated question** (`run qa --with-context`, which
checks that context doesn't change questions that need none):

| Rewrite prompt | Follow-ups, dev (12) | Standalone, dev: rewritten / meaning changed / score vs no context |
|---|---|---|
| rewrite-v1 | 11/12 | 14 of 74 / 3 / −1 question (0.973) |
| rewrite-v2 (stricter) | 10/12 | 3 of 74 / 1 / same (0.986) |
| **rewrite-v3** (shipped) | 10/12 | 5 of 74 / 1 / **same (0.986)** |

- v1 read "returned check" as "When will my security deposit be returned?" after a deposit
  question. v2 stopped such rewrites but under-resolved a real follow-up ("Does **the notice** have
  to be in writing?"). v3 asks for enough of the referent and nothing more, with a made-up example.
  The prompt's examples were chosen not to match any dataset question.
- v3 was chosen on dev, because changing a question the user typed is the worse error: standalone
  questions are far more common than follow-ups, and every rewrite is shown either way.
- **Confirmed once on test:** follow-ups **12/12** (all 11 answerable cited a gold clause; the
  absent one was declined), and standalone questions scored exactly as without context (0.984,
  none worse; 6 rewrites, none changing the meaning).
- The two dev follow-up misses with v3: "Can the rent go up after the first year?" (absent) was
  answered "partially" (it cited the month-to-month clause), and "Does the notice have to be in
  writing?" cited the landlord's notice clauses instead of clause 31.

## Consequences

- The wait before anything useful appears is shorter (see Measurements), and a long or off-track
  answer can be stopped.
- Follow-ups cost one extra short model call each. Questions without earlier exchanges cost
  nothing extra.
- The stream endpoint runs a blocking generator through a worker thread per step. That is fine
  for one local user; with hosting (backlog 3), an async Ollama client would serve many streams
  more cheaply.
- Not done: phone layout (backlog 21), model-suggested follow-up questions (an extra model call
  per answer for little gain), avatars and decorative "AI" styling (house design rules).
