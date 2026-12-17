"""
Sequential testing: when you are allowed to look at the gate.

v2 §12 says "predeclare evaluation dates or use a justified sequential-testing
procedure. Repeatedly checking a 95% interval and stopping at the first
favourable result is not a gate, it is p-hacking." That was stated and never
implemented, which is the usual fate of such sentences.

The temptation is structural, not a lapse of discipline: forecasts accumulate
continuously, the gate is cheap to evaluate, and there is always a reason to
check whether the record is good enough yet. A rule that depends on people not
looking will fail. So the looking is budgeted instead.

`phase1/sequential_peeking.py` measures what unbudgeted looking costs. This
module implements the budget:

  * **Pocock** — a constant, more demanding threshold at every look. Spends the
    budget evenly. Good when an early stop is genuinely valuable.
  * **O'Brien-Fleming** — very demanding early, approaching the nominal level at
    the final look. Preserves almost all power for the end of the study and makes
    early stopping rare but meaningful. The default, because this project's cost
    of a false "it works" vastly exceeds the cost of running the full schedule.

Both are Lan-DeMets alpha-spending functions over the information fraction
t = completed regimes / K_R (protocol v3 §3.6, R-EVAL-3), so the look times do
not have to be fixed in advance -- only K_R and the total one-sided budget.

The boundaries are exact. v2 turned each look's alpha increment into a
threshold on its own, Phi^-1(1 - increment), which ignores that successive
looks share most of their data; at 52 weekly looks that spent 0.68% of a 2.5%
budget and cost a quarter of the power (`phase1/gate_calibration.py`). Here
each boundary is found by recursive numerical integration of the joint
distribution of the score process (Armitage, McPherson & Rowe 1969; Jennison &
Turnbull 2000, ch. 19), computed from the fractions and boundaries of the
looks actually recorded, so an unplanned look time still spends exactly the
budget its fraction allows. Known values are reproduced to four decimals
(`tests/test_stats.py`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import stats


class SequentialError(RuntimeError):
    """The testing schedule was misused."""


@dataclass(frozen=True)
class Look:
    index: int                  # 1-based
    information_fraction: float # 0 < t <= 1
    alpha_spent_cumulative: float
    alpha_this_look: float
    z_threshold: float


def _norm_ppf(p: float) -> float:
    """Inverse standard normal CDF (spine/stats.py: Acklam plus Halley refinement)."""
    if not 0.0 < p < 1.0:
        raise SequentialError(f"quantile out of range: {p}")
    return stats.norm_ppf(p)


def _norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def spend_pocock(t: float, alpha: float) -> float:
    """Cumulative alpha spent by information fraction t. Even across looks."""
    if not 0.0 < t <= 1.0:
        raise SequentialError(f"information fraction must be in (0, 1], got {t}")
    return alpha * math.log(1.0 + (math.e - 1.0) * t)


def spend_obrien_fleming(t: float, alpha: float) -> float:
    """
    Cumulative alpha spent by information fraction t. Very little spent early.

    Lan-DeMets approximation: 2(1 - Phi(z_{alpha/2} / sqrt(t))).
    """
    if not 0.0 < t <= 1.0:
        raise SequentialError(f"information fraction must be in (0, 1], got {t}")
    z = _norm_ppf(1.0 - alpha / 2.0)
    return 2.0 * (1.0 - _norm_cdf(z / math.sqrt(t)))


SPENDING = {"obrien_fleming": spend_obrien_fleming, "pocock": spend_pocock}


def _simpson_weights(n: int, h: float) -> list[float]:
    """Composite Simpson weights for n (odd) equally spaced points."""
    w = [2.0 if i % 2 == 0 else 4.0 for i in range(n)]
    w[0] = w[-1] = 1.0
    return [x * h / 3.0 for x in w]


# Grid resolution for the recursive integration. 401 points per look puts the
# boundaries within 2e-4 of published values (tests/test_sequential.py checks
# K = 2, 3, 5 against Jennison & Turnbull / gsDesign) at about 0.1 s per look.
GRID_POINTS = 401
_LOWER_SD = 8.0
_UPPER_SD = 12.0


def _continuation_density(prev: list[tuple[float, float]]):
    """
    Sub-density of the score process S_k = Z_k·sqrt(t_k) on the continuation
    region after the looks in `prev`, as (grid, weights, density).

    Armitage, McPherson & Rowe (1969); Jennison & Turnbull (2000) ch. 19. Under
    H0, S is Brownian motion in information time, so its increments between
    looks are independent N(0, t_k - t_{k-1}). That independence is the whole
    trick, and it is what the per-look increment rule threw away.
    """
    grid = dens = wts = None
    t_prev = 0.0
    for t, b in prev:
        # A look that spent nothing could not stop: its continuation region is
        # the whole line. 12 SD is the whole line for this purpose.
        hi = min(b, _UPPER_SD) * math.sqrt(t)
        lo = -_LOWER_SD * math.sqrt(t)
        n = GRID_POINTS
        h = (hi - lo) / (n - 1)
        new_grid = [lo + i * h for i in range(n)]
        sd = math.sqrt(t - t_prev)
        if grid is None:
            new_dens = [math.exp(-0.5 * (s / sd) ** 2) / (sd * math.sqrt(2 * math.pi))
                        for s in new_grid]
        else:
            # Only grid points within 9 SD of s contribute (e^-40.5 < 1e-17).
            g0, gh, gn = grid[0], grid[1] - grid[0], len(grid)
            wf = [w * f for w, f in zip(wts, dens)]
            reach = 9.0 * sd
            new_dens = []
            for s in new_grid:
                i0 = max(0, int(math.ceil((s - reach - g0) / gh)))
                i1 = min(gn - 1, int((s + reach - g0) / gh))
                acc = 0.0
                for i in range(i0, i1 + 1):
                    z = (s - grid[i]) / sd
                    acc += wf[i] * math.exp(-0.5 * z * z)
                new_dens.append(acc / (sd * math.sqrt(2 * math.pi)))
        grid, dens, wts = new_grid, new_dens, _simpson_weights(n, h)
        t_prev = t
    return grid, wts, dens, t_prev


def _crossing_probability(state, t: float, b: float) -> float:
    """P(continue through every earlier look, then Z_t >= b) under H0."""
    grid, wts, dens, t_prev = state
    target = b * math.sqrt(t)
    if grid is None:
        return _norm_sf(b)
    sd = math.sqrt(t - t_prev)
    return sum(w * f * _norm_sf((target - u) / sd)
               for u, w, f in zip(grid, wts, dens))


def _norm_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def boundary(
    previous: list[tuple[float, float]],
    t: float,
    alpha: float,
    spending: str = "obrien_fleming",
) -> float:
    """
    The efficacy boundary (z scale) for a look at information fraction `t`,
    given the (fraction, boundary) pairs of the looks already taken.

    Solves  P_H0(no earlier crossing, Z_t >= b) = alpha(t) - alpha(t_prev)
    exactly, by recursive numerical integration. Earlier looks enter through
    their *recorded* boundaries, so a look's threshold never depends on how
    later looks are spaced: that is what lets the information fractions be
    regime counts observed as they arrive rather than a calendar fixed in
    advance (Lan & DeMets 1983).

    Futility is non-binding and plays no part here: the boundary assumes the
    study would have continued, which is conservative if it in fact stops.
    """
    if spending not in SPENDING:
        raise SequentialError(
            f"unknown spending function {spending!r}; choose from {sorted(SPENDING)}")
    if not 0.0 < alpha < 0.5:
        raise SequentialError(f"one-sided alpha must be in (0, 0.5), got {alpha}")
    if not 0.0 < t <= 1.0:
        raise SequentialError(f"information fraction must be in (0, 1], got {t}")
    t_prev = previous[-1][0] if previous else 0.0
    if previous and any(b2[0] <= b1[0] for b1, b2 in zip(previous, previous[1:])):
        raise SequentialError("earlier looks must have increasing information")
    if t <= t_prev:
        raise SequentialError(
            f"a look must add information: t={t:.4f} is not beyond the previous "
            f"look's {t_prev:.4f}")
    fn = SPENDING[spending]
    budget = fn(t, alpha) - (fn(t_prev, alpha) if t_prev > 0 else 0.0)
    if budget <= 1e-15:
        return float("inf")
    state = _continuation_density(previous)
    # Bracket: at b = -6 essentially all surviving mass crosses, which exceeds
    # any increment of a one-sided budget below 0.5; at 12 none does.
    lo, hi = -6.0, 12.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _crossing_probability(state, t, mid) > budget:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-7:
            break
    return 0.5 * (lo + hi)


def schedule(
    n_looks: int,
    alpha: float = 0.025,
    spending: str = "obrien_fleming",
    fractions: list[float] | None = None,
) -> list[Look]:
    """
    Correlation-aware boundaries for a sequence of looks.

    `alpha` is the TOTAL one-sided budget across all looks, not per look.
    `fractions` defaults to equal spacing; the final fraction is always 1, so
    the whole budget is available at the last look.

    The boundaries are exact for Brownian-motion statistics: the realised
    false-positive rate equals `alpha` (to integration accuracy), not merely
    stays below it. The v2 implementation set each threshold from that look's
    increment alone, Phi^-1(1 - dalpha_k), ignoring that the looks share data.
    That is valid but wasteful: at 52 weekly looks it spent 0.68% of a 5%
    budget and missed a real effect 43% of the time
    (phase1/gate_calibration.py).
    """
    if n_looks < 1:
        raise SequentialError("need at least one look")
    if fractions is None:
        fractions = [i / n_looks for i in range(1, n_looks + 1)]
    if len(fractions) != n_looks:
        raise SequentialError("one information fraction per look")
    fractions = list(fractions)
    fractions[-1] = 1.0
    fn = SPENDING.get(spending)
    if fn is None:
        raise SequentialError(
            f"unknown spending function {spending!r}; choose from {sorted(SPENDING)}")

    looks: list[Look] = []
    prev: list[tuple[float, float]] = []
    spent = 0.0
    for i, t in enumerate(fractions, start=1):
        b = boundary(prev, t, alpha, spending)
        cum = fn(t, alpha)
        looks.append(Look(i, t, cum, cum - spent, b))
        spent = cum
        prev.append((t, b))
    return looks


def nominal_p(z_threshold: float) -> float:
    """
    The one-sided p-value a look must reach: 1 - Phi(b).

    With a t statistic on few degrees of freedom the boundary is applied on
    this scale (Jennison & Turnbull 2000, sec. 11.2's significance-level
    approach): reject when the t p-value is at most nominal_p(b). Comparing a t
    statistic directly to a z boundary would be anti-conservative at 11 df.
    """
    return 0.0 if math.isinf(z_threshold) else _norm_sf(z_threshold)


def critical_lower_bound(look: Look, std_error: float) -> float:
    """
    How far above zero the point estimate must sit at this look.

    Expressed as a lower-bound threshold so it drops straight into the existing
    gate: instead of asking `lower > 0`, ask `point - z*se > 0` with z from the
    schedule rather than a fixed 1.96.
    """
    if std_error < 0:
        raise SequentialError("standard error cannot be negative")
    return look.z_threshold * std_error


def gate_fires(point: float, std_error: float, look: Look) -> bool:
    """
    Whether the sequential gate passes at this look.

    Delegates to `critical_lower_bound` rather than recomputing `z * se`. The
    two used to be separate expressions of one rule, which is a rule that can
    come to disagree with itself — and the reporting path would then quote a
    threshold the gate had not actually applied.
    """
    if math.isinf(look.z_threshold):
        return False
    return point > critical_lower_bound(look, std_error)


def describe(looks: list[Look]) -> str:
    out = [f"{'look':>5}{'info':>8}{'alpha_i':>10}{'cum':>10}{'z':>8}"]
    for lk in looks:
        z = "inf" if math.isinf(lk.z_threshold) else f"{lk.z_threshold:.3f}"
        out.append(f"{lk.index:>5}{lk.information_fraction:>8.2f}"
                   f"{lk.alpha_this_look:>10.5f}{lk.alpha_spent_cumulative:>10.5f}{z:>8}")
    return "\n".join(out)
