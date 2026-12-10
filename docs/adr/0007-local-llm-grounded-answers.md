# ADR 0007: Grounded question answering with a local language model

- **Status:** Accepted; amended by ADR 0009 (questions now use the whole lease when it fits)
- **Date:** 2026-12-09

## Context

Phase 4 answers questions about a lease, citing the clause and page behind each claim. It must
separate what the lease says from what the model infers, say when the lease doesn't answer the question,
and never invent lease text.

We weighed a hosted model (Claude; its API can attach citations whose text is guaranteed to come
from the sources) against a local model. **We chose local**, to keep the project free, and lease text
never leaves the machine. The cost is weaker models and no API-level citation guarantee, so we build
the guarantee ourselves (decision 3).

## Decisions

1. **Ollama runs the model.** It is a free, MIT-licensed app that downloads open models and runs them
   on the Mac's GPU, with an HTTP API at `localhost:11434`. Its official Python client (`ollama`) is
   the one new dependency.
   - Alternatives: `llama-cpp-python` (compiles C++ and leaves model files for us to manage) and MLX
     (Mac-only, lower-level).
2. **A provider-neutral `ChatModel` interface** with one method, `complete_json(system, user, schema)`.
   `OllamaChatModel` implements it; a hosted provider could be added without touching the rest.
   - Ollama constrains generation to the JSON schema (`format`), and we still validate the result with
     Pydantic, because a reply cut off at the length limit is invalid.
   - Temperature is 0, for repeatable answers.
3. **Citations by sentence ID; our code supplies the cited text.**
   - The retrieved chunks are split into sentences numbered `source.sentence` (e.g. `[2.3]`), each with
     its exact page and character offsets.
   - The model returns statements labelled `lease_says` or `explanation`, each with the sentence IDs
     it relies on. It never writes quotes, so **a quote can't be invented**. Copying an ID is also easier
     for a small model than copying a sentence exactly.
   - Validation:
     - unknown IDs are dropped and counted;
     - a `lease_says` statement without a valid citation is marked `verified: false`;
     - an answer is `grounded` only if something is cited;
     - contradictions (e.g. "answered" but nothing cited) produce notices.
4. **Page positions are recovered, not stored.** Pages keep their full text. Walking a chunk's lines
   through its pages' lines, skipping repeated headers and footers (ADR 0004), gives every sentence an
   exact (page, offset), ready for highlighting in the frontend.
5. **The context-length trap.** Ollama silently drops the start of a prompt longer than `num_ctx`. We
   set `num_ctx` explicitly (16,384 at first; 32,768 since ADR 0008) and reject a prompt that fills it, so we never answer
   from a truncated lease. A typical question uses about 3,000 tokens.
6. **If no chunk is retrieved, the model is not asked**, and the answer is "not in lease", so it can't
   answer from nothing.
7. **The prompt forbids legal conclusions** ("legal", "illegal", "enforceable") and asks for at most 5
   one-sentence statements. Every response carries a disclaimer. `QA_PROMPT_VERSION` (`qa-v1`) is
   returned with each answer, so evaluation results can be tied to the exact prompt.
8. **Errors:**
   - Ollama not running, model not downloaded, or a timeout: 503 `llm_unavailable`, with the fix in
     the message.
   - An unusable reply: 502 `llm_bad_output`.
9. **Privacy:** logs record ids, counts, token numbers and timings, never questions, answers or lease
   text.

## Measurements

`uv run pytest -m llm -s` asks 30 questions over the three federal leases:
- the 24 from ADR 0006, where the expected clause was fixed from clause titles;
- 6 about topics verified to be absent from each lease (no matching words at all).

Pass criteria, fixed before the first run: at least 18/24 cite the expected clause, and at least 4/6
absent topics are answered "not in lease".

| Model | Cited expected clause | Admitted absent topics | Unverified claims | Invalid IDs | Median / max time |
|---|---|---|---|---|---|
| `qwen3.5:9b`, thinking off | **22/24** | **6/6** | 0 | 0 | 10 s / 18 s |

Both misses are retrieval misses that also appear in ADR 0006 ("Can I paint the walls?", "Can I get my
landlord to fix things that are broken?"). Search didn't surface the relevant clause, and the model
answered "not in lease" or "partially answered" rather than guessing.

`gpt-oss:20b` and `gemma4:26b` were planned for comparison, but their downloads failed (network). The
same test compares them with `LEASELENS_EVAL_LLM_MODELS="qwen3.5:9b,gpt-oss:20b,gemma4:26b"`. Since
qwen3.5:9b already passes clearly and is the smallest (7.6 GB), it is the default.

## Consequences and known limitations

- **Faithfulness isn't checked.** The model can cite a real sentence that doesn't support its statement.
  Measuring that is Phase 5's job.
- 30 developer-written questions are a sanity check, not an evaluation.
- Answers take about 10 s on an M5 with 24 GB; the first question after the model unloads (10 minutes
  idle) also pays its load time.
- ~~The sentence splitter breaks at list markers~~: fixed in ADR 0008. After that change (and the
  larger 32k context the analysis needs), the median answer time is ~14 s; accuracy is unchanged.
- The model holds ~8 GB of memory while loaded, next to the embedding model and Postgres.
- Thinking mode (`LEASELENS_LLM_THINK=true`) has not been measured yet.
