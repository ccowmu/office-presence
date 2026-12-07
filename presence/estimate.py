"""Estimate the number of people from device signals and corrections.

The model is a weighted sum of signals. Registered members count 1 each.
The weights start at PRIOR and move toward the corrections that people
send with `$office count N`. Each correction pulls as hard as
`1 / STRENGTH` of the prior, and its pull halves every HALF_LIFE.
"""

import math
from dataclasses import dataclass

DAY = 86400.0
FEATURES = ("phones", "lone", "companions", "occupied")
# phones: unregistered phones (about 1 person each)
# lone: other personal devices that came without a phone
# companions: devices that came with a phone or a member
# occupied: 1 when anyone seems present; learns people with no device
PRIOR = {"phones": 1.0, "lone": 0.8, "companions": 0.1, "occupied": 0.0}
STRENGTH = 3.0
HALF_LIFE = 30 * DAY


@dataclass(frozen=True)
class Label:
    time: float
    count: int
    members: int
    features: dict[str, float]


@dataclass(frozen=True)
class Estimate:
    value: float
    low: int
    high: int


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve a x = b by Gauss-Jordan elimination (a is positive definite)."""
    n = len(b)
    m = [[*row, b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[pivot] = m[pivot], m[col]
        div = m[col][col]
        m[col] = [v / div for v in m[col]]
        for r in range(n):
            if r != col and m[r][col]:
                factor = m[r][col]
                m[r] = [v - factor * p for v, p in zip(m[r], m[col], strict=True)]
    return [m[i][n] for i in range(n)]


def _fit_once(labels: list[Label], now: float, prior: dict[str, float]) -> dict[str, float]:
    n = len(FEATURES)
    a = [[STRENGTH if i == j else 0.0 for j in range(n)] for i in range(n)]
    b = [STRENGTH * prior[k] for k in FEATURES]
    for lab in labels:
        w = 0.5 ** (max(now - lab.time, 0.0) / HALF_LIFE)
        x = [lab.features.get(k, 0.0) for k in FEATURES]
        y = lab.count - lab.members
        for i in range(n):
            b[i] += w * x[i] * y
            for j in range(n):
                a[i][j] += w * x[i] * x[j]
    solved = _solve(a, b)
    return {k: max(v, 0.0) for k, v in zip(FEATURES, solved, strict=True)}


def _predict(members: int, features: dict[str, float], weights: dict[str, float]) -> float:
    return members + sum(weights[k] * features.get(k, 0.0) for k in FEATURES)


def _spread(labels: list[Label], now: float, weights: dict[str, float]) -> float:
    """Weighted residual size, with a prior of 1 person."""
    total, weight = STRENGTH * 1.0, STRENGTH
    for lab in labels:
        w = 0.5 ** (max(now - lab.time, 0.0) / HALF_LIFE)
        r = lab.count - _predict(lab.members, lab.features, weights)
        total += w * r * r
        weight += w
    return math.sqrt(total / weight)


def fit(
    labels: list[Label], now: float, prior: dict[str, float] = PRIOR
) -> tuple[dict[str, float], float]:
    """Return (weights, sigma). Corrections far from the rest are dropped."""
    if not labels:
        return dict(prior), 1.0
    weights = _fit_once(labels, now, prior)
    if len(labels) >= 5:
        residuals = [
            abs(lab.count - _predict(lab.members, lab.features, weights)) for lab in labels
        ]
        scale = max(1.0, 1.4826 * sorted(residuals)[len(residuals) // 2])
        kept = [lab for lab, r in zip(labels, residuals, strict=True) if r <= 3 * scale]
        if len(kept) < len(labels):
            labels = kept
            weights = _fit_once(labels, now, prior)
    return weights, _spread(labels, now, weights)


def estimate(
    members: int, features: dict[str, float], weights: dict[str, float], sigma: float
) -> Estimate:
    value = _predict(members, features, weights)
    if not features.get("occupied") and not members:
        return Estimate(0.0, 0, 0)
    low = max(members, int(bool(features.get("occupied"))), round(value - sigma))
    high = max(low, round(value + sigma))
    return Estimate(value, low, high)
