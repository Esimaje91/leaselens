# ADR 0008: Lease analysis: key terms and clauses worth a closer look

- **Status:** Accepted; flags found misleading in evaluation and made experimental (ADR 0010)
- **Date:** 2026-12-10

## Context

Beyond answering questions (ADR 0007), a renter wants a summary of the lease: its key terms, and the
clauses that deserve a closer look. The analysis runs on the same local model (`qwen3.5:9b` via Ollama),
so it must be validated by code, not trusted.

## Decisions

1. **13 key terms:**
   - parties
   - property address (with state)
   - lease term
   - renewal
   - rent
   - late and returned-payment fees
   - security deposit
   - utilities
   - pets
   - landlord entry
   - maintenance and repairs
   - ending the lease
   - subletting and occupants

   Each term gets a status:
   - `stated`;
   - `blank_in_form`: the form has blanks for this term;
   - `not_in_lease`;
   - `unclear`.

   It also gets a one- or two-sentence summary and citations by sentence ID, as in ADR 0007, so the
   cited text is always the lease's own.
2. **Key terms come from one request over the whole lease.** We first built one retrieval-backed
   request per term, expecting a small model to lose track in a long prompt. Measured on the three
   fixture leases, one whole-lease request did better and was about three times faster:

   | | One request per term | One request per lease |
   |---|---|---|
   | Correct (39 fields) | 34 | 36 |
   | Key-term time, all three leases | ~6 min | ~2.5 min |

   The per-term method gave topics a blank form doesn't mention at all (late fees, landlord entry)
   status `blank_in_form`; seeing the whole lease avoids that. The per-term method remains the
   fallback when a lease is too long (over 80,000 characters of numbered sentences, ~25k tokens) or the
   whole-lease reply is unusable. Hence the default context is now 32,768 tokens; the HUD lease alone is
   ~16,400.
3. **Flags come from reading every clause, in groups.** Searching for "unusual" isn't possible, so
   clauses are reviewed in groups of up to 5 chunks / 5,000 characters. **A long clause's parts are
   never split across groups**, and the prompt says that a part ending mid-sentence continues in the
   next. Before this, the model flagged our own split points as lease defects. The categories are:
   - one-sided;
   - unusual;
   - ambiguous;
   - blank or incomplete;
   - deadline or penalty.

   The prompt asks for at most 2 flags per group, and code enforces it.
4. **Safeguards are enforced by code, not only requested in the prompt:**
   - **Legal conclusions** ("illegal", "unlawful", "unenforceable", "void", "violates the law") are
     removed: a summary is blanked with a notice, and a flag is dropped. In the first test run this
     caught a real case ("illegal" in the Georgia lease's termination summary).
   - **Uncited claims:** a term marked `stated` or `blank_in_form` without a valid citation becomes
     `unclear`, and a flag without one is dropped.
   - **Unsupported figures:** any number in a summary that isn't in the cited sentences (or the clause
     number) produces a visible warning. This is how invented amounts on blank forms would show up.
5. **Sentence splitting no longer breaks at list markers** ("a.", "7.", "(c).", "iv."). Fragments like
   "The Tenant agrees to: a." made poor citations and were flagged as defects. This also improves Q&A
   citations.
6. **A background job with a status row, no new technology.**
   - `POST /documents/{id}/analysis` records a `running` row and returns 202. A FastAPI background
     task then does the work in its own database session and stores the result or the error.
   - `GET /documents/{id}/analysis` returns the status and result. The result is saved (one per
     document), keyed by model and `analysis-v2`, and re-run only with `?refresh=true`. A failed
     analysis is retried on the next POST.
   - Jobs live in the server process. The runner tracks which analyses this process is running, so a
     `running` row from a stopped server is reported as failed ("interrupted"), never stuck forever.
7. **A model failure on one term or one group of clauses** is recorded as a notice in the result. Only
   an unreachable model fails the whole analysis.

## Measurements

These come from `uv run pytest -m llm -s -k analysis`. The answer key was written from the lease texts
before the first run (`tests/test_llm_analysis.py`). The FTC lease is filled in; both HUD forms are blank
templates. The pass criteria were also fixed in advance.

| Criterion | v1 (per term) | **v2 (final)** | Required |
|---|---|---|---|
| Key terms correct (39) | 34 | **38** | at least 32 |
| Invented figures on blank fields | 0 | **0** | 0 |
| Legal conclusions in output | 0 (1 removed by code) | **0** | 0 |
| Flags without citations | 0 | **0** | 0 |
| Time per lease | 78 / 223 / 192 s | **66 / 183 / 139 s** | under 300 s |
| Flags (FTC / HUD / Georgia) | 6 / 33 / 18 | **6 / 21 / 14** | (judged by hand) |

The only remaining miss: HUD "pets" came back `unclear` rather than `stated`. The clause applies only
to housing for the elderly or disabled, so `unclear` is defensible.

Q&A (ADR 0007), re-run after the splitter change: still 22/24 expected clauses cited and 6/6 absent
topics admitted. But the median answer time rose from 10 s to 14 s, probably because of the larger
32k context window.

## Consequences and known limitations

- **Flag quality is only judged by hand.** Reviewing the v2 flags:
  - Most point at real features of the text. Examples: FTC's $200 minimum cleaning fee, HUD §21 (rent
    owed "whether or not the unit is habitable"), and HUD §38 (pre-empting state law).
  - Some leave out context. The §21 flag omits that it applies only to damage the tenant's household
    caused.
  - A few are weak or still reflect splitting ("ends mid-sentence" in §25).

  Measuring faithfulness and usefulness is Phase 5.
- Results are from three leases, two of them blank federal templates; real filled-in leases will
  differ.
- An analysis takes 1–3 minutes and occupies the model: questions asked meanwhile wait their turn.
- Jobs are lost if the server stops; the row is then reported as interrupted and can be re-run.
- English only; no jurisdiction-specific or legal comparison (deliberately out of scope).
