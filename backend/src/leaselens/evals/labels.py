"""Human-labelling files for faithfulness and flag usefulness, and reading the labels back.

The sample is drawn from saved run results (no model calls), seeded and stratified by lease, and
split into a calibration set (for developing the judge prompt) and a held-out set (for measuring
judge agreement once). Labels are written by a person into the generated TOML file.
"""

import random
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import Any

SEED = 20261211
SUPPORT_LABELS = ("supported", "partially_supported", "unsupported")
USEFULNESS_LABELS = ("useful", "not_useful", "misleading")

INSTRUCTIONS = """\
# Faithfulness and flag labels. Fill in `label` (and `usefulness` for flags), then save.
#
# For every item: read the CLAIM, then ONLY the CITED sentences under it. Judge whether the cited
# sentences back the claim. Do not use the rest of the lease or general knowledge: a claim that is
# true somewhere else in the lease, but not in what it cites, is not supported by its citations.
#
# label (one of):
#   "supported"            the cited text states this (paraphrase is fine).
#   "partially_supported"  part of it is supported; or it leaves out a condition or qualifier
#                          that changes its meaning; or it overstates (e.g. "must" where the text
#                          says "may").
#   "unsupported"          the cited text does not say this, or says something different.
#
# Examples (made up, not from these leases):
#   claim  "Rent is due on the 1st."      cited "Rent is payable on the first day of each month."
#          -> supported
#   claim  "Pets are not allowed."         cited "No pets without the Landlord's written consent."
#          -> partially_supported (drops the consent exception)
#   claim  "The deposit earns interest."   cited "The deposit will be returned within 30 days."
#          -> unsupported
#
# For flags, also fill `usefulness` (one of):
#   "useful"       a renter would be glad this was pointed out.
#   "not_useful"   accurate but trivial, or routine boilerplate.
#   "misleading"   could give a renter a wrong impression of the lease.
#
# `note` is optional: a few words on anything borderline helps later.
# Please label without looking up what any model said about these items.
"""


def _lit(text: str) -> str:
    """A TOML literal multi-line string (no escaping needed unless it contains ''')."""
    if "'''" in text:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    return "'''\n" + text + "'''"


def _cited(citations: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"[{c['id']}] (clause {c['clause']}) {' '.join(c['text'].split())}" for c in citations
    )


def sample_items(
    qa_runs: list[dict[str, Any]],
    analysis_run: dict[str, Any] | None,
    *,
    statements: int,
    flags: int,
    calibration_fraction: float = 2 / 3,
) -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    pool: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for run in qa_runs:
        for record in run["records"]:
            for index, statement in enumerate(record["statements"]):
                if statement["kind"] == "lease_says" and statement["citations"]:
                    pool[record["lease"]].append(
                        {
                            "kind": "statement",
                            "source": f"{record['id']}#{index}",
                            "lease": record["lease"],
                            "context": record["question"],
                            "claim": statement["text"],
                            "citations": statement["citations"],
                        }
                    )
    chosen = _stratified(pool, statements, rng)
    if analysis_run and flags:
        by_lease: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for i, flag in enumerate(analysis_run["flags"]):
            by_lease[flag["lease"]].append(
                {
                    "kind": "flag",
                    "source": f"{flag['lease']}#flag{i}",
                    "lease": flag["lease"],
                    "context": f"{flag['category']} | question to ask: {flag['question_to_ask']}",
                    "claim": flag["reason"],
                    "citations": flag["citations"],
                }
            )
        chosen += _stratified(by_lease, flags, rng)
    rng.shuffle(chosen)
    cut = round(len(chosen) * calibration_fraction)
    for number, item in enumerate(chosen, start=1):
        item["id"] = f"item-{number:03d}"
        item["set"] = "calibration" if number <= cut else "heldout"
    return chosen


def _stratified(
    pool: dict[str, list[dict[str, Any]]], n: int, rng: random.Random
) -> list[dict[str, Any]]:
    """n items, spread across leases in proportion to their pool sizes (at least one each)."""
    total = sum(len(v) for v in pool.values())
    chosen: list[dict[str, Any]] = []
    for _lease, items in sorted(pool.items()):
        k = min(len(items), max(1, round(n * len(items) / total)))
        chosen += rng.sample(items, k)
    rng.shuffle(chosen)
    return chosen[:n]


def write_label_file(items: list[dict[str, Any]], path: Path, sources: list[str]) -> None:
    parts = [INSTRUCTIONS, f"# Sampled from: {', '.join(sources)}\n"]
    for item in items:
        parts.append(
            "[[items]]\n"
            f'id = "{item["id"]}"\n'
            f'kind = "{item["kind"]}"\n'
            f'set = "{item["set"]}"\n'
            f'source = "{item["source"]}"\n'
            f"context = {_lit(item['context'])}\n"
            f"claim = {_lit(item['claim'])}\n"
            f"cited = {_lit(_cited(item['citations']))}\n"
            'label = ""\n' + ('usefulness = ""\n' if item["kind"] == "flag" else "") + 'note = ""\n'
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts), encoding="utf-8")


def read_labels(path: Path) -> list[dict[str, Any]]:
    """The labelled items; raises ValueError listing any invalid labels."""
    items: list[dict[str, Any]] = tomllib.loads(path.read_text(encoding="utf-8"))["items"]
    problems = [
        f"{i['id']}: label {i['label']!r}" for i in items if i["label"] not in SUPPORT_LABELS
    ] + [
        f"{i['id']}: usefulness {i['usefulness']!r}"
        for i in items
        if i["kind"] == "flag" and i["usefulness"] not in USEFULNESS_LABELS
    ]
    if problems:
        raise ValueError("Missing or invalid labels:\n  " + "\n  ".join(problems))
    return items
