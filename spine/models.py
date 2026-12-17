"""
Forecasting models: baseline, independent, market-conditioned.

Three models, deliberately kept apart because they answer different questions and
each can fail without the others noticing (v2 §5.2):

  * **Baseline** — the reference class alone, deadline-aware. The thing any
    claimed skill must beat before it is worth discussing.
  * **Independent** — baseline plus evidence, produced *without seeing the target
    price*. Measures what the evidence system knows on its own.
  * **Market-conditioned** — tests whether the evidence adds anything beyond the
    contemporaneous price, which is the only version of "edge" that matters.

Two things this module gets right that v1 did not:

**Deadlines are a hazard problem.** "Will X happen by date D" is not a static
probability that happens to have a date attached. If events arrive at rate λ over
an exposure window, then P(by D) = 1 − exp(−λ·t), and the reference class must
supply λ from *events per unit exposure*, not k/n. A static estimator gives the
same answer with three days left as with three months, which is plainly wrong and
was exactly what §5.3 objected to.

**The market-conditioned model shrinks toward the market, not toward zero.** The
correct prior for "we have no edge" is the price itself — b = 1, a = 0 — so the
ridge penalty pulls there. A model regularised toward zero would, absent
evidence, confidently predict 50% on everything.

Stdlib only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import stats

# Estimates are clamped away from certainty. Not a probability cap in the v1
# sense — the whole open interval remains reachable — but 0 and 1 are not
# forecasts, they are claims of omniscience, and they break log-odds arithmetic.
EPS_BP = 1

# Two-sided 80% normal quantile: every registered interval is a central 80%.
Z_80 = 1.2815515655446004


class ModelError(RuntimeError):
    """The model could not produce a forecast from the inputs given."""


def logit(p: float) -> float:
    if not 0.0 < p < 1.0:
        raise ModelError(f"logit undefined at p={p}")
    return math.log(p / (1.0 - p))


def expit(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def to_bp(p: float) -> int:
    """Probability to basis points, clamped off the endpoints."""
    return max(EPS_BP, min(10000 - EPS_BP, round(p * 10000)))


@dataclass(frozen=True)
class Forecast:
    p_est_bp: int
    p_lo_bp: int
    p_hi_bp: int
    uncertainty_method: str
    kind: str                      # 'baseline' | 'independent' | 'market_conditioned'
    components: dict               # everything needed to reconstruct the number

    def width_bp(self) -> int:
        return self.p_hi_bp - self.p_lo_bp


def widen_to_floor(f: Forecast, floor_bp: int) -> Forecast:
    """
    Widen an interval to the horizon class's registered floor (R-PROB-3).

    Log-odds intervals collapse near 0 and 1, so a confident forecast can come
    out narrower than the floor and be refused at registration. Widening is the
    sanctioned response: it can only raise coverage, so it never makes the
    stated nominal level false, and the estimate itself does not move. The
    widening is recorded in the components so it is visible on reconstruction.
    """
    if floor_bp < 0 or floor_bp >= 10000 - 2 * EPS_BP:
        raise ModelError(f"width floor out of range: {floor_bp}")
    lo, hi = f.p_lo_bp, f.p_hi_bp
    short = floor_bp - (hi - lo)
    if short <= 0:
        return f
    lo = max(EPS_BP, lo - (short + 1) // 2)
    hi = min(10000 - EPS_BP, max(hi, lo + floor_bp))
    lo = min(lo, hi - floor_bp)
    comps = dict(f.components)
    comps["widened_to_floor_bp"] = floor_bp
    return Forecast(f.p_est_bp, lo, hi, f.uncertainty_method, f.kind, comps)


# ---------------------------------------------------------------------------
# reference class -> hazard
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ReferenceClass:
    """
    A frozen reference class.

    `k` events observed over `exposure_units` of exposure — country-years,
    case-weeks, whatever the family's natural unit is. `n` is retained for the
    static case but the hazard path uses exposure, which is the whole point of
    §5.3: a class of 40 cases where 4 resolved says nothing until you know
    whether that was over 40 weeks or 40 years.
    """
    name: str
    version: int
    k: int
    n: int
    exposure_units: float
    alpha: float
    beta: float

    def static_rate(self) -> float:
        """Beta-smoothed event probability, ignoring time. Use only for fixed-window events."""
        return (self.k + self.alpha) / (self.n + self.alpha + self.beta)

    # Optional explicit Gamma(a, b) prior on the event rate: a in events, b in
    # this class's exposure unit. When absent, the Beta prior's alpha + beta
    # pseudo-cases are converted at the class's mean exposure per case (below).
    rate_prior_events: float | None = None
    rate_prior_exposure: float | None = None

    def rate_prior(self) -> tuple[float, float]:
        """
        The Gamma(a, b) prior on the rate, in this class's exposure unit.

        A Beta prior is a statement about a *probability per case*; reusing its
        alpha and beta as a rate prior, as v2 did with (k + alpha)/(E + alpha +
        beta), makes the prior's weight depend on the unit chosen for exposure:
        the same class measured in days instead of weeks would get a prior
        seven times weaker. The conversion here is unit-invariant. The alpha +
        beta pseudo-cases each carry the class's mean exposure E/n, and alpha of
        them are events, so

            a = alpha,   b = (alpha + beta) * E / n.

        With one unit of exposure per case it reduces to the static Beta rate,
        which is the consistency check tests/test_phase2b.py pins.
        """
        if self.exposure_units <= 0:
            raise ModelError(f"{self.name}: exposure_units must be positive for a hazard")
        if self.rate_prior_events is not None or self.rate_prior_exposure is not None:
            if not (self.rate_prior_events and self.rate_prior_exposure
                    and self.rate_prior_events > 0 and self.rate_prior_exposure > 0):
                raise ModelError(
                    f"{self.name}: an explicit rate prior needs both a > 0 and b > 0")
            return self.rate_prior_events, self.rate_prior_exposure
        if self.n <= 0:
            raise ModelError(f"{self.name}: a derived rate prior needs n > 0")
        return self.alpha, (self.alpha + self.beta) * self.exposure_units / self.n

    def rate_posterior(self) -> tuple[float, float]:
        """Gamma(k + a, E + b): the conjugate posterior for a Poisson rate."""
        a, b = self.rate_prior()
        return self.k + a, self.exposure_units + b

    def hazard(self) -> float:
        """Posterior mean events per unit exposure (Gamma-Poisson). Deadline-aware."""
        shape, rate = self.rate_posterior()
        return shape / rate

    def hazard_interval(self, level: float = 0.80) -> tuple[float, float]:
        """
        Central credible interval for the rate, from Gamma quantiles.

        Exact for the stated model, unlike v2's mean +/- 1.96 sd, which went
        negative for small k and was clamped. Nominal 80% by default, matching
        the registered `gamma_hazard_80` method.
        """
        if not 0.0 < level < 1.0:
            raise ModelError(f"credible level must be in (0, 1), got {level}")
        shape, rate = self.rate_posterior()
        tail = (1.0 - level) / 2.0
        return (stats.gamma_ppf(tail, shape, rate),
                stats.gamma_ppf(1.0 - tail, shape, rate))


def hazard_to_probability(rate: float, time_remaining: float) -> float:
    """
    P(at least one event in the remaining window) under a constant hazard.

        P = 1 − exp(−rate · t)

    Constant hazard is an assumption, not a law. It is right for "has a scheduled
    thing happened yet" and wrong where risk concentrates near the deadline; the
    family's own model should replace it where that matters.
    """
    if rate < 0:
        raise ModelError("hazard rate cannot be negative")
    if time_remaining < 0:
        raise ModelError("time remaining cannot be negative")
    return 1.0 - math.exp(-rate * time_remaining)


def _beta_ppf(q: float, a: float, b: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if stats.betainc(a, b, mid) < q:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


# The closed vocabulary of interval methods (protocol v3 R-PROB-4): what each
# interval covers and at what nominal level. A method not listed here has no
# stated meaning, and the ledger refuses it.
UNCERTAINTY_METHODS = {
    "beta_posterior_80": ("the reference-class probability", 0.80),
    "gamma_hazard_80": ("the class event rate, mapped to the deadline", 0.80),
    "market_residual_80": ("the recalibrated market probability", 0.80),
    "shifted_plus_model_risk": ("nothing: a declared heuristic", None),
}


# ---------------------------------------------------------------------------
# baseline
# ---------------------------------------------------------------------------

def baseline_forecast(
    rc: ReferenceClass,
    time_remaining: float | None = None,
    deadline_aware: bool = True,
) -> Forecast:
    """
    The reference class alone. Everything else must beat this.

    With `deadline_aware`, the probability decays as the window closes — which is
    the behaviour §5.3 required and a static rate cannot produce.
    """
    if deadline_aware:
        if time_remaining is None:
            raise ModelError("deadline_aware baseline needs time_remaining")
        rate = rc.hazard()
        lo_rate, hi_rate = rc.hazard_interval()
        p = hazard_to_probability(rate, time_remaining)
        lo = hazard_to_probability(lo_rate, time_remaining)
        hi = hazard_to_probability(hi_rate, time_remaining)
        method = "gamma_hazard_80"
        prior_a, prior_b = rc.rate_prior()
        comps = {"hazard": rate, "time_remaining": time_remaining,
                 "hazard_lo": lo_rate, "hazard_hi": hi_rate,
                 "rate_prior_a": prior_a, "rate_prior_b": prior_b}
    else:
        p = rc.static_rate()
        a, b = rc.k + rc.alpha, rc.n - rc.k + rc.beta
        sd = math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1)))
        # Exact Beta quantiles by bisection on the regularised incomplete beta.
        lo, hi = _beta_ppf(0.10, a, b), _beta_ppf(0.90, a, b)
        method = "beta_posterior_80"
        comps = {"static_rate": p, "posterior_sd": sd}

    comps.update({"reference_class": rc.name, "version": rc.version,
                  "k": rc.k, "n": rc.n, "exposure_units": rc.exposure_units})
    return Forecast(to_bp(p), to_bp(min(lo, p)), to_bp(max(hi, p)), method,
                    "baseline", comps)


# ---------------------------------------------------------------------------
# independent
# ---------------------------------------------------------------------------

def independent_forecast(
    base: Forecast,
    contributions: list[float],
    lambda_sig: float = 1.0,
    lambda_version: str = "unset",
    widen_per_contribution_bp: int = 25,
    budget_logodds: float = 2.0,
) -> Forecast:
    """
    Baseline updated by evidence, in log-odds. Never sees the market price.

        logit(p) = logit(p0) + clip( sum_c phi_c, -B, +B )

    `contributions` are the already-capped phi_c from
    `claim_contract_effects.final_contribution`, and **lambda is already inside
    them** (spine/evidence.contribution forms llr * w * lambda, then clips).
    v2 multiplied the sum by lambda again here, so any lambda > 1 breached every
    per-claim cap: v1's failure, reintroduced one function later. Here
    `lambda_sig` is recorded for reconstruction and checked to be the value the
    contributions were formed with by the caller; it is not applied again
    (protocol v3 R-EVD-3).

    `budget_logodds` is the total evidence budget B (R-EVD-4). Without it,
    twenty capped claims move a forecast twenty caps. Its default of 2.0
    log-odds (odds x7.4) is a declared placeholder in spine/params.py.

    The interval *widens* with each contribution applied. Evidence moves the
    estimate and adds model risk at the same time; a forecast that got more
    confident purely because more news arrived would be counting corroboration
    as certainty.
    """
    if lambda_sig < 0:
        raise ModelError("lambda_sig cannot be negative")
    if budget_logodds <= 0:
        raise ModelError("the evidence budget B must be positive")

    p0 = base.p_est_bp / 10000.0
    if lambda_sig == 0.0:
        contributions = []
    raw = sum(contributions)
    shift = max(-budget_logodds, min(budget_logodds, raw))
    p = expit(logit(p0) + shift)

    lo0, hi0 = base.p_lo_bp / 10000.0, base.p_hi_bp / 10000.0
    lo = expit(logit(lo0) + shift)
    hi = expit(logit(hi0) + shift)
    widen = widen_per_contribution_bp * len(contributions)

    return Forecast(
        to_bp(p),
        max(EPS_BP, to_bp(lo) - widen),
        min(10000 - EPS_BP, to_bp(hi) + widen),
        "shifted_plus_model_risk",
        "independent",
        {"base_p_bp": base.p_est_bp, "n_contributions": len(contributions),
         "total_shift_logodds": shift, "raw_sum_logodds": raw,
         "budget_logodds": budget_logodds,
         "budget_binding": abs(raw) > budget_logodds,
         "lambda_sig": lambda_sig, "lambda_applied_in": "evidence.contribution",
         "lambda_version": lambda_version,
         "contributions": list(contributions)},
    )


# ---------------------------------------------------------------------------
# market-conditioned
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MarketFit:
    a: float
    b: float
    se_a: float
    se_b: float
    n: int
    kappa: float

    def __iter__(self):
        # Unpacks as (a, b), which is what callers of the v2 function expected.
        return iter((self.a, self.b))


def fit_market_conditioned(
    market_p: list[float],
    outcomes: list[int],
    ridge: float = 10.0,
) -> MarketFit:
    """
    Fit `logit P(y=1) = a + b * logit(q)` by penalised maximum likelihood,
    maximising  loglik(a, b) - (kappa/2) * [a^2 + (b - 1)^2],  kappa = `ridge`.

    Shrinking toward the *market* is the point. The null hypothesis of this
    project is "the price is already right", so with no data the fit must return
    the price unchanged. A conventional ridge toward zero would instead return
    50% for everything, which is not a humble prior - it is a confident and wrong
    one.

    v2 fitted this by least squares against logit(0.999) and logit(0.001) as
    stand-ins for the outcomes. That is not an estimator of this model: on a
    perfectly calibrated market it returned b = 2.80 instead of 1
    (phase1/gate_calibration.py). Logistic regression on logit(price) is
    Cox's (1958) recalibration, and is the standard way to measure the
    favourite-longshot pattern in prediction markets, whose slopes run near 1.3
    at long horizons on Polymarket political markets (Le, arXiv:2602.19520).
    The fit SHOULD be made per horizon tier for that reason.

    `ridge` is deliberately large by default: with a few dozen observations the
    honest answer is close to "defer to the market". Returns a MarketFit that
    also unpacks as (a, b).
    """
    if len(market_p) != len(outcomes):
        raise ModelError("market_p and outcomes must be the same length")
    if not market_p:
        raise ModelError("no observations to fit")
    if ridge < 0:
        raise ModelError("the penalty kappa cannot be negative")
    if any(o not in (0, 1) for o in outcomes):
        raise ModelError("outcomes must be 0 or 1")

    rows = [[1.0, logit(min(0.9999, max(0.0001, q)))] for q in market_p]
    try:
        fit = stats.logistic_fit(rows, list(outcomes), penalty=ridge,
                                 center=[0.0, 1.0])
    except stats.StatsError as e:
        raise ModelError(f"market-conditioned fit failed: {e}") from e
    return MarketFit(fit.coef[0], fit.coef[1], fit.se[0], fit.se[1],
                     len(outcomes), ridge)


def market_conditioned_forecast(
    market_p: float,
    a: float,
    b: float,
    adjustment_logodds: float = 0.0,
    residual_sd_logodds: float = 0.5,
    model_version: str = "unset",
) -> Forecast:
    """
    `logit(p) = a + b·logit(q) + f(x, h)`, with the adjustment supplied by the
    family model.

    The uncertainty here is residual dispersion around the fit, so a
    market-conditioned forecast that merely echoes the price still carries an
    interval — it is a model output, not an observation.
    """
    if not 0.0 < market_p < 1.0:
        raise ModelError(f"market price must be in (0,1), got {market_p}")
    if residual_sd_logodds < 0:
        raise ModelError("residual sd cannot be negative")

    z = a + b * logit(market_p) + adjustment_logodds
    p = expit(z)
    # Central 80% predictive interval in log-odds (protocol v3 R-PROB-4).
    lo = expit(z - Z_80 * residual_sd_logodds)
    hi = expit(z + Z_80 * residual_sd_logodds)

    return Forecast(
        to_bp(p), to_bp(lo), to_bp(hi),
        "market_residual_80", "market_conditioned",
        {"market_p": market_p, "a": a, "b": b,
         "adjustment_logodds": adjustment_logodds,
         "residual_sd_logodds": residual_sd_logodds,
         "model_version": model_version,
         "departure_from_market_bp": to_bp(p) - to_bp(market_p)},
    )


def departure_from_market_bp(f: Forecast) -> int:
    """
    How far a market-conditioned forecast strays from the price.

    The quantity to watch in ablations: if it is near zero across the board, the
    evidence layer is adding nothing the price did not already contain, and that
    is the most likely scientific failure mode (§15, item 4).
    """
    if f.kind != "market_conditioned":
        raise ModelError("departure is only defined for market-conditioned forecasts")
    return f.components["departure_from_market_bp"]
