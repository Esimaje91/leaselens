"""Human-readable summaries of a results document, and paired comparison of two runs."""

from typing import Any

from leaselens.evals.runner import qa_scores, retrieval_scores
from leaselens.evals.stats import paired_diff


def _fmt(est: Any) -> str:
    if not isinstance(est, dict) or "value" not in est:
        return str(est)
    if est["n"] == 0:
        return "n/a"
    return f"{est['value']:.3f} [{est['low']:.3f}, {est['high']:.3f}] n={est['n']}"


def describe(run: dict[str, Any]) -> str:
    meta = run["meta"]
    lines = [
        f"# {meta['suite']} on {meta['split']}  (dataset {meta['dataset_version']})",
        f"commit {meta.get('git_commit', 'unknown')[:10]}"
        f"{' (uncommitted changes)' if meta.get('git_dirty') else ''}"
        f" | {meta['started_at']} | config {meta['config']}",
        "",
    ]
    summary = run["summary"]
    if meta["suite"] == "retrieval":
        for mode, metrics in summary.items():
            lines.append(f"## {mode}")
            lines += [f"  {name:28} {_fmt(value)}" for name, value in metrics.items()]
    else:
        lines += [f"  {name:28} {_fmt(value)}" for name, value in summary.items()]
        if "cache" in run:
            lines.append(f"  {'model cache':28} {run['cache']}")
    return "\n".join(lines)


def _item_scores(run: dict[str, Any], mode: str | None) -> dict[str, dict[str, float]]:
    if run["meta"]["suite"] == "retrieval":
        assert mode is not None
        return {r["id"]: retrieval_scores(r, mode) for r in run["records"] if mode in r}
    return {r["id"]: qa_scores(r) for r in run["records"]}


def compare(a: dict[str, Any], b: dict[str, Any], *, mode_a: str | None, mode_b: str | None) -> str:
    """Paired comparison of b against a on the questions both scored."""
    if a["meta"]["suite"] != b["meta"]["suite"]:
        raise ValueError("Runs are from different suites.")
    lines = [f"# Comparing B against A ({a['meta']['suite']})"]
    for label, run, mode in (("A", a, mode_a), ("B", b, mode_b)):
        lines.append(
            f"{label}: {run['meta']['config']}{f' mode={mode}' if mode else ''} "
            f"commit {run['meta']['git_commit'][:10]} dataset {run['meta']['dataset_version']}"
        )
    if a["meta"]["dataset_version"] != b["meta"]["dataset_version"]:
        lines.append("WARNING: different dataset versions; only shared question ids are compared.")
    scores_a, scores_b = _item_scores(a, mode_a), _item_scores(b, mode_b)
    names = sorted({n for s in scores_a.values() for n in s})
    lines.append("")
    for name in names:
        values_a = {i: s[name] for i, s in scores_a.items() if name in s}
        values_b = {i: s[name] for i, s in scores_b.items() if name in s}
        result = paired_diff(values_a, values_b)
        est = result.diff
        lines.append(
            f"  {name:22} B-A = {est.value:+.3f} [{est.low:+.3f}, {est.high:+.3f}] n={est.n}"
            f"  better: {len(result.b_only)}  worse: {len(result.a_only)}"
        )
        if result.a_only or result.b_only:
            lines.append(f"      worse in B: {', '.join(result.a_only) or '-'}")
            lines.append(f"      better in B: {', '.join(result.b_only) or '-'}")
    return "\n".join(lines)
