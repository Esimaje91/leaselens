"""Judge agreement with human labels, and faithfulness of a whole run."""

from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from leaselens.evals.cache import CachingChatModel
from leaselens.evals.judge import JUDGE_PROMPT_VERSION, binary, judge_items
from leaselens.evals.labels import _cited
from leaselens.evals.stats import bootstrap, bootstrap_kappa
from leaselens.llm.ollama_model import OllamaChatModel


def judge_model(model: str, host: str, cache_dir: Path, *, think: bool = False) -> CachingChatModel:
    inner = OllamaChatModel(model, host=host, think=think, num_ctx=8192, timeout_seconds=600)
    return CachingChatModel(
        inner, cache_dir, options={"think": think, "num_ctx": 8192, "role": "judge"}
    )


def agreement(items: Sequence[dict[str, Any]], chat: CachingChatModel) -> dict[str, Any]:
    verdicts = judge_items(items, chat)
    human = [i["label"] for i in items]
    judged = [v.verdict for v in verdicts]
    k3, k2 = (
        bootstrap_kappa(human, judged),
        bootstrap_kappa([binary(h) for h in human], [binary(j) for j in judged]),
    )
    confusion = Counter(zip(human, judged, strict=True))
    return {
        "judge": chat.model_id,
        "judge_prompt": JUDGE_PROMPT_VERSION,
        "n": len(items),
        "kappa_3class": _est(k3),
        "kappa_binary": _est(k2),
        "accuracy": round(sum(h == j for h, j in zip(human, judged, strict=True)) / len(items), 3),
        "confusion": {f"{h} -> {j}": n for (h, j), n in sorted(confusion.items())},
        "disagreements": [
            {
                "id": i["id"],
                "human": i["label"],
                "judge": v.verdict,
                "reason": v.reason,
                "claim": i["claim"],
            }
            for i, v in zip(items, verdicts, strict=True)
            if i["label"] != v.verdict
        ],
        "cache": {"hits": chat.hits, "misses": chat.misses},
    }


def run_items(run: dict[str, Any]) -> list[dict[str, Any]]:
    """Every cited claim in a Q&A or analysis results document, ready to judge."""
    items = []
    if run["meta"]["suite"] == "qa":
        for record in run["records"]:
            for index, st in enumerate(record["statements"]):
                if st["kind"] == "lease_says" and st["citations"]:
                    items.append(
                        {
                            "id": f"{record['id']}#{index}",
                            "lease": record["lease"],
                            "context": record["question"],
                            "claim": st["text"],
                            "cited": _cited(st["citations"]),
                        }
                    )
    elif run["meta"]["suite"] == "analysis":
        for record in run["records"]:
            if record["citations"] and record["summary"]:
                items.append(
                    {
                        "id": record["id"],
                        "lease": record["lease"],
                        "context": f"key term: {record['key']}",
                        "claim": record["summary"],
                        "cited": _cited(record["citations"]),
                    }
                )
        for index, flag in enumerate(run["flags"]):
            items.append(
                {
                    "id": f"{flag['lease']}#flag{index}",
                    "lease": flag["lease"],
                    "context": f"review flag ({flag['category']})",
                    "claim": flag["reason"],
                    "cited": _cited(flag["citations"]),
                }
            )
    return items


def faithfulness(items: Sequence[dict[str, Any]], chat: CachingChatModel) -> dict[str, Any]:
    verdicts = judge_items(items, chat)
    labels = [v.verdict for v in verdicts]
    summary: dict[str, Any] = {
        label: _est(bootstrap([float(x == label) for x in labels]))
        for label in ("supported", "partially_supported", "unsupported")
    }
    for lease in dict.fromkeys(i["lease"] for i in items):
        subset = [v for i, v in zip(items, labels, strict=True) if i["lease"] == lease]
        summary[f"supported[{lease}]"] = f"{subset.count('supported')}/{len(subset)}"
    records = [
        {**i, "verdict": v.verdict, "reason": v.reason}
        for i, v in zip(items, verdicts, strict=True)
    ]
    return {
        "records": records,
        "summary": summary,
        "judge": chat.model_id,
        "judge_prompt": JUDGE_PROMPT_VERSION,
        "cache": {"hits": chat.hits, "misses": chat.misses},
    }


def _est(e: Any) -> dict[str, Any]:
    return {"value": round(e.value, 3), "low": round(e.low, 3), "high": round(e.high, 3), "n": e.n}
