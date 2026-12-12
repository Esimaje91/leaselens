# ADR 0009: Evaluation harness, and what it changed

- **Status:** Accepted
- **Date:** 2026-12-10

## Context

Phases 3–4 were checked with about 30 hand-written questions. The same questions guided changes and
judged them, and differences of 2 points out of 24 were read as signal. Phase 5 replaces this with a
repeatable evaluation.

## Decisions

1. **A versioned dataset in TOML** (`backend/evals/datasets/`; Python reads TOML with no extra
   dependency): 154 questions over the three fixture leases. Each question has:
   - gold clauses (any one counts as answering it);
   - a type: `answerable`, `partially` or `absent`;
   - a style: `lease_vocabulary` or `paraphrase`;
   - an author and a split.

   Gold labels come from the lease text, and absent topics were checked by word search. The
   dataset version is recorded with every run. A test (`test_committed_dataset_is_valid`) checks that
   ids are unique, the PDFs are unchanged (sha256), and every gold clause exists in the lease as the
   chunker reads it.
2. **A dev/test split.** Dev has 82 questions (including the 30 seen in development) and is used while
   improving. Test has 72 and is run only to confirm decisions. **19 test questions were written by
   the project owner without seeing the assistant's set**: the two examples from the instructions
   were relabelled as the assistant's, since they aren't independent. This limits the "wrote the
   test, then tuned to it" bias.
3. **Metrics:**
   - **Retrieval:** hit@k, recall@k (k = 1, 3, 5), MRR, nDCG@5, computed over clauses (a clause's parts
     count once).
   - **Q&A:**
     - gold-clause citation rate;
     - false abstention (saying "not in lease" when it is);
     - abstention precision and recall on absent questions;
     - status by question type;
     - unverified-claim rate;
     - invalid citation IDs;
     - latency;
     - breakdowns by style and author.
4. **Statistics:** 95% percentile-bootstrap intervals (2,000 resamples, seeded) on every headline
   number. Comparisons are **paired** (bootstrap on per-question differences), listing the questions
   that got better or worse. Pure Python, no dependency.
5. **Reproducibility:** each results file records the git commit (and whether there were uncommitted
   changes), the dataset version, models, settings and prompt version. Model replies are **cached**
   by model, options, prompt and schema, so re-scoring is free and only changed configurations call
   the model.
6. **A command-line harness:** `python -m leaselens.evals validate | run | show | compare`. Results
   are git-ignored; this ADR records the ones that drove decisions.

## Results that changed the system

**Retrieval** (dev, 74 answerable):

| Mode | hit@1 | hit@3 | MRR |
|---|---|---|---|
| keyword | 0.689 [0.58, 0.80] | 0.811 | 0.753 |
| semantic | 0.770 | 0.878 | 0.837 |
| hybrid | 0.811 | 0.878 | 0.854 |
| hybrid + reranker | **0.865** [0.78, 0.95] | **0.946** | **0.910** |

Paired comparisons:
- **hybrid vs keyword:** hit@1 +0.122 [+0.054, +0.203]; 9 questions better, 0 worse.
- **reranker vs hybrid:** hit@3 +0.068 [+0.014, +0.135]; 5 better, 0 worse. It fixes the long-standing
  misses "Can I paint the walls?" and "fix things that are broken". At hit@1 the gain is +0.054
  [−0.027, +0.149] (not significant).

→ **The reranker is now on by default** (about 0.5 s per search).

**Q&A: retrieval (8 chunks) vs the whole lease** (`qwen3.5:9b`):

| | Dev (82) | Test (72, held out) |
|---|---|---|
| Gold cited, retrieval | 0.946 | 0.935 |
| Gold cited, whole lease | **1.000** | **0.952** |
| Paired difference | **+0.054 [+0.014, +0.108]**, 4 better / 0 worse | +0.016 [0.000, +0.048], 1 better / 0 worse |
| Abstention recall (absent topics) | retrieval 8/8, whole 7/8 | both 10/10 |
| Median latency | 12.9 s → 9.8 s | 10.6 s → **6.6 s** |

Whole-lease answers cite as many clauses (1.34 vs 1.39) with the same precision (0.90 gold), so the
gain is not from citing more. Every retrieval miss was a retrieval failure (the right clause never
reached the model). The whole lease is faster because Ollama reuses the processed lease prefix across
questions.

→ **Q&A now answers from the whole lease when it fits** (≤ 80,000 characters of numbered sentences,
about 25k tokens; the same threshold as the analysis in ADR 0008), and falls back to hybrid retrieval
with the reranker for longer leases, with a notice. `LEASELENS_QA_CONTEXT` can force either method.
The shipped setting, re-run through the harness, reproduces the whole-lease results exactly (all 154
replies came from the cache).

The decision was made on dev and confirmed once on test. On test alone the gain is not significant,
but its direction matches, and the whole lease was never worse on any question and was faster.

**By author** (test, whole lease): assistant-written questions 0.978 (n = 46); **owner-written
0.875** (n = 16). The independent questions are harder. That is the bias the held-out set exists to
expose, and it means the assistant-written numbers overstate real-world accuracy.

### Re-measured on 2026-12-12 (after the abbreviation-splitting fix and re-processing)

Same datasets, shipped settings (whole lease when it fits), all replies new (the fix changed the
sentence text the model sees):

| | Dev (82) | Test (72, held out) |
|---|---|---|
| Gold cited (answerable + partially) | 0.986 [0.96, 1.00] (was 1.000) | **0.984** [0.95, 1.00] (was 0.952) |
| False abstentions | 0 | 0 |
| Abstention recall (absent topics) | 7/8 (unchanged) | 10/10 |
| Owner-written questions | (all in test) | **16/16** (was 0.875) |
| Retrieval hit@3, hybrid + reranker (dev) | 0.946 (unchanged) | |

The one dev miss (ga-32, "Can I have a pet?") mentions the pet-rules attachment in an uncited
explanation and cites an unrelated clause; the abstention miss (hud-59) says no fee is stated but
labels itself `partially_answered`. Both are model judgement, not extraction faults. On test, the
fixes recovered the owner-written questions that fragmented sentences had broken. The test median
latency in this run (13.7 s) is not comparable: another request shared the model during it (ADR 0014
has clean timings).

## Consequences and known limitations

- **The retrieval pipeline (ADRs 0005–0006) now mainly serves long leases and the search endpoint.**
  On the documents measured, reading the whole lease beats retrieving from it. Leases longer than
  about 25k tokens haven't been evaluated yet.
- **Scoring `partially` questions is a judgment call.** For two owner-written partial questions (a
  storm relocation; a late fee in a lease that mentions only a grace period), the model said "not in
  lease" while citing the right clause. These count as misses. The labels are kept as written, and the
  two annotators disagreed on one similar case (ga-33 vs user-20).
- **Small samples:** 8–10 absent questions per split; intervals are wide.
- **Three leases, two of them blank federal templates.**
- **Faithfulness is not measured yet** (whether cited sentences support the claim): that's Phase 5B.
- Test results have now been seen once. Further tuning should use dev only, or a new test set.
