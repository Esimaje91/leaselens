# Backlog: things we decided to come back to

Everything deferred during the build, in one place. Each item links to where it was decided. Add to
this list whenever something is postponed.

**Review of 2026-12-12** (after Phase 7): every item was decided: do now, defer (with a reason), or
drop. Items marked *Do now* are worked through in this order: quick fixes (15, 20, 10), re-measure
(6), question history (22), flags redesign (1). OCR (4) was deferred on 2026-12-12 (see below), and
Phase 8 (the answering experience, ADR 0014) and a first-visit welcome with a sample lease (ADR 0011
addendum) were added after the review.

## Do now

| # | Item | Decision | Status |
|---|---|---|---|
| 15 | Filled forms: a value followed by another run of underscores still reads as blank (`ALL ______`); documents stored before a form fix keep old text until re-processed | Fix, and add a way to re-process stored documents | Done: continuation blanks dropped; `python -m leaselens.reprocess` rebuilds stored documents (all six re-processed) |
| 20 | Highlight rectangles assume an unrotated page whose crop box starts at (0, 0) | Fix, with a rotated-page test | Done: rectangles follow page rotation; crop offsets verified (tests) |
| 10 | How `partially` questions are scored (an answer citing the right clause while saying "not fully covered" counted as wrong) | Decide and record the rule | Done: a `partially` question counts as correct if a gold clause is cited, whatever the verdict (`qa_scores`) |
| 6 | Re-measure Q&A, analysis and faithfulness after the abbreviation-splitting fix | Re-run the harness; update the ADR numbers | Done: Q&A test 0.984 (was 0.952), dev 0.986; faithfulness test 0.908, dev 0.874; key terms 0.954 (ADRs 0009, 0010) |
| 22 | Question history is not saved between visits | Save it per lease | Done: saved per lease, shown when the Ask tab opens, clearable; deleted with the lease |
| 1 | **Review flags** (13 of 19 judged misleading) | Redesign: only deadline/penalty and blank-to-fill flags, quote-backed and code-checked; owner labels ~15 new flags; keep or drop by the result | Done: redesigned (`analysis-v3.1`); owner's labels 15/15 useful, 0 misleading (rule fixed beforehand: at most 1 misleading, at least half useful). Flags now shown in the Summary tab (ADR 0013) |

## Deferred (with the reason)

| # | Item | Why it stays deferred | Source |
|---|---|---|---|
| 2 | Comparison with the law | Needs a chosen jurisdiction and authoritative, versioned, dated legal sources: a project of its own | Phase 4 plan, ADR 0008 |
| 3 | Authentication / accounts, then public hosting (HTTPS, a server able to run the models, backups, image size ~700 MB) | Costs money and is a product decision; LeaseLens works locally, bound to localhost (merged: former 18, 24) | ADR 0012 |
| 4 | **Scanned PDFs (OCR)**: currently reported as `no_text_layer`. Plan: Tesseract (free, local), clearly marked in the UI, measured on scanned test leases | Deferred 2026-12-12 to close the project for now: needs Tesseract installed (Homebrew, not on this machine) and scanned test leases. **First item to pick up next** | Phase 1, review of 2026-12-12 |
| 26 | A headline sentence for the summary ("A 12-month lease at $1,850 a month") | New model-written text: needs citations, figure checks and an evaluation before it is shown | ADR 0015 |
| 27 | Select a sentence in the PDF and ask about it | Needs a selectable text layer and mapping selections to lease offsets; the largest item of the design review | ADR 0015 |
| 28 | Search inside the PDF | Not needed for the main flows; left out rather than shown as a dead button | ADR 0015 |
| 7 | Leases longer than ~25k tokens; the retrieval fallback untested on real long leases | Needs a real long lease to test with | ADR 0009 |
| 8 | Compare other answering models; thinking mode for answers | ~30 GB of downloads; `qwen3.5:9b` passes | ADRs 0007, 0010 |
| 9 | More leases (especially real filled-in ones); a second human labeller | Needs data and people | ADRs 0009, 0010 |
| 11 | A stricter faithfulness judge (the current one is lenient, unreliable on flags) | No better local judge available yet | ADR 0010 |
| 14 | Chunker: lettered top-level clauses, two-column layouts, signature blocks, sparse headers, same-indentation nested lists | Fix when a real lease shows one | ADR 0004 |
| 17 | Analysis jobs are lost on server restart (reported as interrupted) | Fine for one local user; matters with hosting (3) | ADR 0008 |
| 19 | Only English (stemming, embedding model, prompts) | Scope | ADRs 0005, 0006 |
| 21 | Phone layout (the lease page is desktop-first) | A local desktop app; matters with hosting (3) | ADR 0011 |
| 23 | Metrics and dashboards (Prometheus, Grafana) | Matters with hosting (3) | ADR 0012 |
| 25 | Model-backed evaluations in CI | Needs a machine with Ollama as a CI runner | ADR 0012 |

## Dropped or merged

| # | Item | Why |
|---|---|---|
| 5 | Privacy of hosted options | A standing rule, not a task: now a design principle in the README |
| 12 | Tune BM25, top-k, chunk size | Q&A reads the whole lease; retrieval is only the long-lease fallback, so tuning rarely matters |
| 13 | Embedding model's 512-token truncation | Same reason: affects only the long-lease fallback |
| 16 | Hand-maintained abbreviation list | Adequate and tested |
| 18, 24 | Docker image size | Duplicates; merged into 3 (it only matters for hosting) |
