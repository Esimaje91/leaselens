# ADR 0010: Faithfulness, analysis values and flags: evaluation, and what it found

- **Status:** Accepted
- **Date:** 2026-12-11

## Context

Phase 5A (ADR 0009) measured whether answers cite the right clause, but not whether a cited sentence
actually supports what the answer claims (faithfulness). It also hadn't tested value extraction (no
filled-in leases) or the analysis flags. Phase 5B adds all three.

## Decisions

1. **Faithfulness is judged per claim against its cited sentences only.** The labels are
   `supported`, `partially_supported` (dropped condition, added content, overstatement) and
   `unsupported`. Only `lease_says` statements and flags are judged; explanations make no claim about
   the lease.
2. **Human labels first, then an LLM judge validated against them.**
   - The project owner labelled 79 items (60 answer statements, 19 flags), sampled with a seed and
     stratified by lease, without seeing any model verdict.
   - The items were split 53/26 into calibration (for developing the judge prompt) and held-out (for
     one agreement measurement).
   - **Pre-registered rule:** trust the judge at scale only if binary κ (supported vs not) ≥ 0.6 on the
     held-out set.
3. **The judge is a different model family from the answering model** (`gemma4:26b` judging
   `qwen3.5:9b`), to avoid self-preference. This was measured, not assumed (below).
4. **Judge prompt v2** was developed on calibration items only, with at most two attempts. Each rule
   traces to a calibration disagreement:
   - absence claims need visible evidence of the absence;
   - content added beyond the citation makes a claim at most partially supported;
   - automatic sentence fragments are not defects in the lease;
   - a blank followed by a value counts as filled;
   - harmless paraphrase is still supported.

   Thinking mode was tried and dropped: some items ran past a 10-minute per-call timeout on the
   laptop, twice.
5. **Filled-in test leases.** HUD-92236's 31 form fields were filled with fictional values
   (`evals/make_filled_leases.py`; copies A, B and C) to give exact ground truth for value extraction.
   Copies A and B were looked at while fixing extraction (below) and became dev. **Copy C was generated
   after the fix as a fresh held-out test** and evaluated once. Because these leases are generated, a
   contaminated test set costs one script run to replace.
6. **Analysis evaluation in the harness** (`run analysis`). The 39-field answer key moved to
   `evals/datasets/analysis.toml` (now the single source; the live test reads it), plus expected values
   for the filled copies and a **must-flag list** (clauses a careful reader would point out) for flag
   recall.
7. **New harness commands:**
   - `labels make`: writes the labelling file, and refuses to overwrite one that holds labels;
   - `labels agree --set calibration|heldout|all`;
   - `run faithfulness --from <results>`.

## Bugs found by this evaluation, and fixed

1. **Filled-in PDF forms lost their values' positions.** Viewers draw form fields as a separate layer.
   MuPDF emitted that layer's text at the end of each page, so on a filled-in lease "Jordan Rivera" and
   "$1,150.00" ended up in unrelated clauses, far from their blanks.
   - The model then reported the rent as "blank in form".
   - An earlier claim (Phase 1) that filled values were extracted rested on a one-off check that only
     confirmed the text appeared *somewhere*.
   - **Fix:** `fill_form_blanks` writes each field's value over the underscores beneath it, using
     character positions. Fields not over a blank are inserted at their position, or as a fallback
     placed after the nearest line (`place_form_values`). PDFs without filled fields are unchanged.
   - Filled copies now read, for example, "shall be $1,150.00 per month".
2. **Sentences were split at abbreviations.** "Attachment No. 1 – Owner's Certification" became the
   fragments "Attachment No." and "1 – Owner's Certification". The analysis model then flagged
   "attachment numbers are left blank".
   - Found through the owner's labelling notes.
   - **Fix:** no sentence break after common abbreviations ("No.", "Inc.", "C.F.R.", "Sec."...).

## Results

**Analysis values on filled-in leases** (pass mark ≥ 80%, 0 invented figures):

| | Before the fix (A + B) | After (A + B, dev) | **Copy C (held-out, once)** |
|---|---|---|---|
| Values correct | 7/12 | 11/12 | **6/6** |
| Invented figures | 0 | 0 | **0** |
| Key terms correct (status + citation) | 20/26 | 23/26 | 12/13 |

All 65 key terms, dev: 0.938 [0.88, 0.99]. Must-flag recall: 11/12 on dev (missed FTC §6) and 2/2 on
copy C. One lease is a confirmation, not a precise estimate.

**Judge agreement with the owner's labels** (binary κ, supported vs not):

| | Calibration (53) | **Held-out (26), once** | All 79 |
|---|---|---|---|
| gemma4:26b, judge-v2 | 0.563 | **0.885** [0.52, 1.00], 92% accuracy | 0.658 [0.45, 0.84], 82% |
| qwen3.5:9b judging its own output | | | 0.465 [0.24, 0.68], 77% |

The held-out check **passed the pre-registered rule**. The held-out set was easier than calibration,
though (20/26 plainly supported, no human "unsupported", only 5 flags), and the split views are less
flattering:

| gemma4 vs human | Agreement | κ binary | Claims passed that the human rejected |
|---|---|---|---|
| Answer statements (60) | 92% | 0.57 [0.17, 0.88] | 4 of 8 |
| Flags (19) | 74% | 0.46 [0.14, 0.79] | 5 of 9 |

→ The judge is used for **answer statements**, where it is accurate but **lenient**, so its
faithfulness rate is an upper bound. It is **not used for flags**; the human labels are the evidence
there. Self-judging (`qwen` on its own answers) is clearly worse, especially on flags (κ 0.13): the
self-preference effect, measured.

**Faithfulness of answers** (the shipped whole-lease Q&A, ADR 0009):

| | Supported | Partially | Unsupported |
|---|---|---|---|
| Judge, dev (215 statements) | **0.874** [0.83, 0.92] | 0.098 | 0.028 |
| Judge, test (155 statements) | **0.884** [0.83, 0.94] | 0.077 | 0.039 |
| Owner's labels (60-statement sample) | **0.867** (52/60) | 0.117 | 0.017 |

About 87% of claims about the lease are fully backed by their citations. Most of the rest drop a
condition or overstate slightly. Some "unsupported" cases were fragments caused by the abbreviation
bug, which is now fixed.

**Flags** (owner's labels, 19 flags; about 13 are distinct, since copies A, B and the Georgia lease
share a base form):

| Usefulness | Useful | Not useful | **Misleading** |
|---|---|---|---|
| | 4 | 2 | **13** |

Causes:
- **4 were artifacts of our processing** (split fragments, pre-fix form values); these are now fixed.
- **9 overstated or misread the clause.** Examples: reading "without cost" as the tenant paying; "waives
  all responsibility" for a clause about work already done; "no cap or formula" (not provable from one
  sentence); a landlord's 30-day notice duty described as a tenant deadline.
- **The useful ones are real:** HUD §21 (rent owed "whether or not the unit is habitable"), §38
  (pre-empting state law), §26 (recertification penalties).

## Consequences

- **Flags are not fit to show users in their current form:** two thirds misled. That breaks the
  project's core rule against fabricating or distorting lease content. **Decision for Phase 6:**
  - flags stay out of the default interface; the API still returns them, and Phase 6 labels
    them experimental wherever they appear;
  - they are re-measured after the splitter fix;
  - a stricter flag design is needed before they are shown (e.g. only quote-backed
    `deadline_or_penalty` and `blank_or_incomplete` flags).
- **Answers are the trustworthy core**, at about 87% fully faithful. The UI should always show the cited
  sentences next to every claim, because 1 in 8 claims is only partly backed.
- Q&A and analysis results above predate the abbreviation fix; the re-measurement below
  supersedes them.
- **Limitations:**
  - one human labeller (no inter-annotator agreement beyond the one disagreement in ADR 0009);
  - small held-out sets;
  - three base leases;
  - the judge's leniency means faithfulness may be slightly overstated.

## Re-measured on 2026-12-12 (after the abbreviation fix, form fixes and re-processing)

| | Before | After |
|---|---|---|
| Faithfulness (judge), dev: supported / partially / unsupported | 0.874 / 0.098 / 0.028 | **0.874** [0.83, 0.92] / 0.107 / 0.019 |
| Faithfulness (judge), test | 0.884 / 0.077 / 0.039 | **0.908** [0.86, 0.95] / 0.067 / 0.025 |
| Key terms correct, dev (65) | 0.938 | **0.954** [0.89, 1.00] |
| Values correct, filled copies A and B / C | 11/12, 6/6 | **12/12, 6/6** |
| Invented figures | 0 | 0 |
| Must-flag recall, dev | 11/12 | 3/12 (flags redesigned, see below) |

Flags were redesigned (`analysis-v3`, ADR 0013): only deadlines, fees and penalties for the tenant,
and blanks still empty, each backed by a quote that code finds in the cited sentence. Most of the
must-flag clauses are one-sided terms (HUD §21, §38...), a category the redesign drops on purpose,
so the fall in recall is the expected cost. Whether the new flags are shown depends on the owner's
labels of 15 of them (rule fixed beforehand in ADR 0013).

