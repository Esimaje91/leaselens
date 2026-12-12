# Backlog: things we decided to come back to

Everything deferred during the build, in one place. **After the last phase we go through this list
item by item** and decide: do it, keep deferring (with a reason), or drop it. Add to it whenever
something is postponed. Each item links to where it was decided.

## Product and safety

| # | Item | Why it was deferred | Source |
|---|---|---|---|
| 1 | **Review flags**: redesign (e.g. only quote-backed deadline/penalty and blank-field flags), re-measure, then decide whether they appear in the UI | Human labels found 13 of 19 misleading; kept out of the default screens in Phase 6 | ADR 0010 |
| 2 | **Comparison with the law**: choose a jurisdiction and authoritative, versioned, dated legal sources | Needs a deliberate decision on jurisdiction and sources; out of scope so far | Phase 4 plan, ADR 0008 |
| 3 | **Authentication / accounts, then public hosting** (HTTPS, a server able to run the models, backups) | Anyone who can reach the app can read and delete every document; hosting a model costs money. Phase 7 packaged the app for a machine you control, bound to localhost | README, ADR 0012 |
| 4 | **Scanned PDFs (OCR)**: currently reported as `no_text_layer`, not read | Not in the original scope | ADR 0002 |
| 5 | **Privacy of hosted options**: if a hosted model or embedding API is ever used, review its data terms first | Everything is local today | ADRs 0006, 0007 |

## Quality and evaluation

| # | Item | Why it was deferred | Source |
|---|---|---|---|
| 6 | Re-measure Q&A and analysis after the abbreviation-splitting fix (the harness re-runs automatically: cache keys change) | Fix landed after the 5A/5B measurements | ADR 0010 |
| 7 | Leases longer than ~25k tokens: not evaluated; the retrieval fallback is untested on real long leases | No long fixture lease | ADR 0009 |
| 8 | Compare other answering models (`gpt-oss:20b`, `gemma4:26b` as answerer) and thinking mode for answers | `qwen3.5:9b` passed; downloads interrupted; thinking timed out for the judge | ADRs 0007, 0010 |
| 9 | More leases, especially real filled-in ones; a second human labeller for inter-annotator agreement | Only three base leases; one labeller | ADRs 0009, 0010 |
| 10 | Scoring of `partially` questions (two annotators disagreed on one) | Judgment call, recorded | ADR 0009 |
| 11 | The faithfulness judge is lenient (passed half the claims the human rejected) and unreliable on flags | Best available locally; thinking mode impractical | ADR 0010 |
| 12 | Tune BM25 parameters, top-k, chunk size / overlap on the dev set | Textbook defaults used | ADRs 0004, 0005 |

## Known technical limitations

| # | Item | Source |
|---|---|---|
| 13 | Embedding model's 512-token limit truncates long chunks (2 of 99 fixture chunks) | ADR 0006 |
| 14 | Chunker: lettered top-level clauses, two-column layouts, signature blocks, headers on fewer than half the pages, same-indentation nested lists | ADR 0004 |
| 15 | Filled forms: a value followed by a second run of underscores still reads as blank (e.g. `ALL ______`); documents stored before the form fix keep the old text until re-ingested | ADR 0010 |
| 16 | Sentence splitter: abbreviation list is hand-maintained | ADR 0010 |
| 17 | Analysis background jobs are lost on server restart (reported as interrupted) | ADR 0008, Phase 7 |
| 18 | Docker image size with the ONNX runtime and models; models must be bundled or pre-downloaded | ADR 0006, Phase 7 |
| 19 | Only English (stemming, embedding model, prompts) | ADRs 0005, 0006 |
| 20 | Highlight rectangles assume an unrotated page whose crop box starts at (0, 0); rotated or offset pages would misalign | ADR 0011 |
| 21 | Phone layout: the lease page is desktop-first (PDF and panel side by side) | ADR 0011 |
| 22 | Question history is not saved between visits | ADR 0011 |
| 23 | Metrics and dashboards (e.g. Prometheus, Grafana): structured logs and readiness only so far | ADR 0012 |
| 24 | Image size (~700 MB: ONNX Runtime, numpy, PyMuPDF); a model-less 'API only' image could be smaller | ADR 0012 |
| 25 | CI doesn't run the model-backed evaluations (`-m model`, `-m llm`); a scheduled job on a machine with Ollama could | ADR 0012 |
