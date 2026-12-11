"""Small-sample statistics: percentile bootstrap intervals, and paired comparisons.

With ~100 items per split, a few points' difference is often noise; every headline number is
reported with a 95% interval, and comparisons are paired (same items, two configurations).
Pure Python and seeded, so intervals are reproducible.
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass

RESAMPLES = 2000
SEED = 20261210


@dataclass(frozen=True, slots=True)
class Estimate:
    value: float
    low: float
    high: float
    n: int

    def __str__(self) -> str:
        if self.n == 0:
            return "n/a (n=0)"
        return f"{self.value:.3f} [{self.low:.3f}, {self.high:.3f}] (n={self.n})"


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _percentiles(samples: list[float]) -> tuple[float, float]:
    samples.sort()
    return samples[int(0.025 * len(samples))], samples[int(0.975 * len(samples)) - 1]


def bootstrap(values: Sequence[float], *, resamples: int = RESAMPLES, seed: int = SEED) -> Estimate:
    """Mean of ``values`` (e.g. 0/1 per item) with a 95% percentile-bootstrap interval."""
    if not values:
        return Estimate(0.0, 0.0, 0.0, 0)
    rng = random.Random(seed)
    n = len(values)
    samples = [mean([values[rng.randrange(n)] for _ in range(n)]) for _ in range(resamples)]
    low, high = _percentiles(samples)
    return Estimate(mean(values), low, high, n)


@dataclass(frozen=True, slots=True)
class PairedDiff:
    diff: Estimate  # mean(b) - mean(a), with interval
    a_only: list[str]  # items where a scored and b did not (b got worse)
    b_only: list[str]  # items where b scored and a did not (b got better)


def paired_diff(
    a: dict[str, float], b: dict[str, float], *, resamples: int = RESAMPLES, seed: int = SEED
) -> PairedDiff:
    """Difference b - a over the items both runs scored. Resampling items (not runs) keeps the
    pairing, which is far more sensitive than comparing two independent intervals."""
    ids = sorted(a.keys() & b.keys())
    deltas = [b[i] - a[i] for i in ids]
    return PairedDiff(
        diff=bootstrap(deltas, resamples=resamples, seed=seed),
        a_only=[i for i in ids if a[i] > b[i]],
        b_only=[i for i in ids if b[i] > a[i]],
    )


def cohen_kappa(a: Sequence[str], b: Sequence[str]) -> float:
    """Agreement between two raters beyond chance: (p_observed - p_chance) / (1 - p_chance).
    1 = perfect, 0 = chance level. Undefined (returned as 1.0) when both raters use one label."""
    if len(a) != len(b) or not a:
        raise ValueError("need two equally long, non-empty label sequences")
    n = len(a)
    labels = set(a) | set(b)
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    chance = sum((list(a).count(lab) / n) * (list(b).count(lab) / n) for lab in labels)
    return 1.0 if chance == 1 else (observed - chance) / (1 - chance)


def bootstrap_kappa(
    a: Sequence[str], b: Sequence[str], *, resamples: int = RESAMPLES, seed: int = SEED
) -> Estimate:
    rng = random.Random(seed)
    n = len(a)
    samples = []
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        samples.append(cohen_kappa([a[i] for i in idx], [b[i] for i in idx]))
    low, high = _percentiles(samples)
    return Estimate(cohen_kappa(a, b), low, high, n)
