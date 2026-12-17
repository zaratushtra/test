"""
Anytime-valid monitoring of the paired score difference.

The group-sequential gate (spine/sequential.py) is the confirmatory test: it
asks whether the model's advantage over the market generalises across regimes,
and it may be looked at only on its declared schedule. That leaves a gap
between looks. Somebody will watch the running record every day, and the
question they are really asking is a different one: *on the forecasts made so
far, is the model doing worse than simply quoting the price?* If so, paper
trading on it should stop now, not at the next scheduled look.

That question has an exact answer that survives continuous monitoring. Choe &
Ramdas ("Comparing sequential forecasters", Operations Research 72(4), 2024)
show that a confidence sequence for the running average of *conditional*
expected score differences

    Delta_t = (1/t) * sum_{i<=t} E[ S(q_i, y_i) - S(p_i, y_i) | F_{i-1} ]

can be built from bounded score differences with no assumption about how
forecasts or outcomes are generated, other than that each forecast is fixed
before its outcome. It is valid at every stopping time simultaneously, so it can
be checked after every resolution at no cost in error rate.

We use the predictable plug-in empirical-Bernstein (PrPl-EB) sequence of
Waudby-Smith & Ramdas ("Estimating means of bounded random variables by
betting", JRSS-B 86(1), 2024), on x_i = (d_i + 1)/2 in [0, 1] where d_i is the
paired Brier difference in [-1, 1]:

    lambda_i  = min( sqrt( 2 log(2/alpha) / (sigma2_{i-1} * i * log(1 + i)) ), c )
    psi(l)    = ( -log(1 - l) - l ) / 4
    v_i       = 4 (x_i - mu_{i-1})^2
    centre_t  = sum lambda_i x_i / sum lambda_i
    radius_t  = ( log(2/alpha) + sum v_i psi(lambda_i) ) / sum lambda_i
    mu_t      = (1/2 + sum_{i<=t} x_i) / (t + 1)
    sigma2_t  = (1/4 + sum_{i<=t} (x_i - mu_i)^2) / (t + 1)

with c = 1/2. The running intersection is reported, which is also valid.

**What this is not.** Its estimand is the average advantage *on these events*,
not across regimes. A shared shock (one model version, one news cycle) moves
every conditional mean together, and the sequence will faithfully report the
average it produced. That is why it is a harm monitor and never the gate: it is
the right tool to say "stop, this is losing", and the wrong one to say "this
generalises". tests/test_anytime.py measures both its time-uniform coverage and
that limitation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


class AnytimeError(RuntimeError):
    """The monitor was given something it cannot be valid for."""


TRUNCATION = 0.5


@dataclass(frozen=True)
class ConfidenceSequence:
    n: int
    alpha: float
    lower: float          # running intersection, on the difference scale [-1, 1]
    upper: float
    centre: float

    @property
    def harm(self) -> bool:
        """The model is doing worse than the benchmark, with anytime validity."""
        return self.upper < 0.0

    @property
    def benefit(self) -> bool:
        return self.lower > 0.0


def _path(xs: list[float], alpha: float):
    """Yield (centre, lower, upper) on the [0,1] scale after each observation."""
    if not 0.0 < alpha < 1.0:
        raise AnytimeError(f"alpha must be in (0, 1), got {alpha}")
    log_term = math.log(2.0 / alpha)
    mu_prev, sig2_prev = 0.5, 0.25
    sum_x = 0.0
    sum_sq = 0.0
    sum_l = sum_lx = sum_vpsi = 0.0
    lo_run, hi_run = 0.0, 1.0
    for i, x in enumerate(xs, start=1):
        if not 0.0 <= x <= 1.0:
            raise AnytimeError(f"observation {x} outside [0, 1]")
        lam = min(math.sqrt(2.0 * log_term / (sig2_prev * i * math.log(1.0 + i))),
                  TRUNCATION)
        psi = (-math.log(1.0 - lam) - lam) / 4.0
        v = 4.0 * (x - mu_prev) ** 2
        sum_l += lam
        sum_lx += lam * x
        sum_vpsi += v * psi
        centre = sum_lx / sum_l
        radius = (log_term + sum_vpsi) / sum_l
        lo_run = max(lo_run, centre - radius)
        hi_run = min(hi_run, centre + radius)
        # predictable plug-ins for the next step
        sum_x += x
        mu_i = (0.5 + sum_x) / (i + 1)
        sum_sq += (x - mu_i) ** 2
        sig2_prev = (0.25 + sum_sq) / (i + 1)
        mu_prev = mu_i
        yield centre, lo_run, hi_run


def confidence_sequence(diffs: list[float], alpha: float = 0.05) -> ConfidenceSequence:
    """
    The anytime-valid interval for the running mean conditional difference,
    after all of `diffs` (each in [-1, 1], positive = model better).

    `diffs` MUST be in the order the outcomes became known. An order chosen
    after seeing the outcomes breaks the martingale structure it relies on.
    """
    if not diffs:
        raise AnytimeError("no observations")
    xs = []
    for d in diffs:
        if not -1.0 <= d <= 1.0:
            raise AnytimeError(f"score difference {d} outside [-1, 1]")
        xs.append((d + 1.0) / 2.0)
    centre = lo = hi = None
    for centre, lo, hi in _path(xs, alpha):
        pass
    if lo > hi:
        # The running intersection can only be empty if the sequence has
        # already failed, which has probability at most alpha. Say so.
        lo = hi = centre
    return ConfidenceSequence(len(diffs), alpha, 2 * lo - 1, 2 * hi - 1,
                              2 * centre - 1)


def path(diffs: list[float], alpha: float = 0.05) -> list[tuple[float, float]]:
    """(lower, upper) on the difference scale after each observation."""
    xs = [(d + 1.0) / 2.0 for d in diffs]
    return [(2 * lo - 1, 2 * hi - 1) for _, lo, hi in _path(xs, alpha)]
