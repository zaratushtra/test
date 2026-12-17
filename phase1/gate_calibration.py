#!/usr/bin/env python3
"""
Does the Phase 3 gate have the error rates the protocol says it has?

`serial_dependence.py` established *why* the gate must work at the level of
regimes, and `sequential_peeking.py` established that unbudgeted looking
inflates the error rate. Neither measured the instruments that resulted, at the
sample sizes the protocol actually requires. This does, for the protocol v3
review (`docs/PROTOCOL-REVIEW.md`), and every figure that review quotes as
measured comes from here.

Three measurements, each against a case where the right answer is known. Each
reports the **v2 procedure** (kept here as a local reference copy, so the
review's figures stay reproducible after the code changed) beside the
**current implementation** in spine/, which is what Phase 2b of the protocol
requires to come out nominal:

  [1] **Twelve regimes.** v2's gate bootstrapped regime means and fired when
      the 2.5th percentile cleared zero. With the true effect at zero it should
      fire 2.5% of the time. v2 reported 4.0% "(nominal)" from 200 trials,
      which has a 95% interval of roughly 1.7%-7.7% and so could not tell. The
      current gate is `scoring.regime_t_test`, t on k - 1 df.

  [2] **The sequential schedule.** v2 set each look's threshold from that
      look's increment of alpha alone, ignoring that successive looks share
      most of their data: valid, and wasteful. The current
      `sequential.schedule` computes exact boundaries by recursive numerical
      integration; a simulation-calibrated version is kept as an independent
      cross-check of it.

  [3] **The market-conditioned fit.** On a perfectly calibrated market the fit
      `logit(p) = a + b·logit(q)` must return b ≈ 1. v2 fitted it by least
      squares on logit(0.999)/logit(0.001); the current
      `models.fit_market_conditioned` is penalised maximum likelihood. An
      independent Newton-Raphson MLE is kept as a cross-check.

    python3 phase1/gate_calibration.py            # ~1-2 minutes
    python3 phase1/gate_calibration.py --quick    # a fifth of the trials

Stdlib only.
"""

from __future__ import annotations

import argparse
import math
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spine import models, scoring, sequential  # noqa: E402
from spine.scoring import Observation  # noqa: E402

# t quantile for 11 degrees of freedom, upper 2.5%. Twelve regimes, one mean
# each, so the regime-level comparison has k - 1 = 11 degrees of freedom.
T_975_DF11 = 2.200985


# ---------------------------------------------------------------------------
# v2 reference copies: what the code did before protocol v3
# ---------------------------------------------------------------------------

def v2_increment_bounds(looks: int, alpha: float) -> list[float]:
    """v2 sequential.schedule: z_k = Phi^-1(1 - (alpha(t_k) - alpha(t_k-1)))."""
    out, prev = [], 0.0
    for k in range(1, looks + 1):
        cum = sequential.spend_obrien_fleming(k / looks, alpha)
        inc = cum - prev
        out.append(sequential._norm_ppf(1.0 - inc) if inc > 0 else float("inf"))
        prev = cum
    return out


def v2_least_squares(qs: list[float], ys: list[int]) -> float:
    """v2 models.fit_market_conditioned(ridge=0): OLS on logit(0.999/0.001)."""
    xs = [math.log(q / (1 - q)) for q in qs]
    zs = [math.log(0.999 / 0.001) if y else math.log(0.001 / 0.999) for y in ys]
    n, sx, sy = len(xs), sum(xs), sum(zs)
    sxx = sum(x * x for x in xs)
    sxy = sum(x * z for x, z in zip(xs, zs))
    return (n * sxy - sx * sy) / (n * sxx - sx * sx)


# ---------------------------------------------------------------------------
# [1] twelve regimes
# ---------------------------------------------------------------------------

def regime_fpr(trials: int, k: int, dist: str, resamples: int,
               rng: random.Random) -> tuple[float, float, float]:
    """
    (v2 percentile bootstrap, t interval, spine regime_t_test) false-positive
    rates with the true effect at zero.
    """
    pct = tint = lib = 0
    lo_i = int(0.025 * resamples)
    for _ in range(trials):
        if dist == "normal":
            means = [rng.gauss(0.0, 1.0) for _ in range(k)]
        else:   # right-skewed regime effects with mean exactly zero
            means = [rng.expovariate(1.0) - 1.0 for _ in range(k)]
        boot = sorted(statistics.fmean(rng.choice(means) for _ in range(k))
                      for _ in range(resamples))
        if boot[lo_i] > 0:
            pct += 1
        se = statistics.stdev(means) / math.sqrt(k)
        if statistics.fmean(means) - T_975_DF11 * se > 0:
            tint += 1
        # The library path: one observation per regime whose paired Brier
        # difference equals the (scaled) regime mean. Outcome 0 against a 0.5
        # benchmark gives diff = 0.25 - p^2, so p = sqrt(0.25 - d). The test is
        # scale-invariant, so scaling by 0.02 changes nothing but keeps d < 0.25.
        obs = [Observation(math.sqrt(0.25 - 0.02 * m), 0, 0.5, f"r{j}")
               for j, m in enumerate(means)]
        if scoring.regime_t_test(obs).p_one_sided <= 0.025:
            lib += 1
    return pct / trials, tint / trials, lib / trials


# ---------------------------------------------------------------------------
# [2] the sequential schedule
# ---------------------------------------------------------------------------

def z_paths(rng: random.Random, n: int, looks: int, drift: float) -> list[list[float]]:
    """
    The z-statistic at each of `looks` equally spaced looks.

    A Brownian motion observed at information fractions k/K: the canonical
    joint distribution of a sequentially monitored z-test. `drift` is the
    expected z at the final look, so drift = 1.96 + 0.8416 gives a single final
    test 80% power at one-sided 2.5%.
    """
    out = []
    step_sd = math.sqrt(1.0 / looks)
    for _ in range(n):
        w, zs = 0.0, []
        for k in range(1, looks + 1):
            w += rng.gauss(drift / looks, step_sd)
            zs.append(w / math.sqrt(k / looks))
        out.append(zs)
    return out


def crossing_rate(paths: list[list[float]], bounds: list[float]) -> float:
    return sum(any(z > b for z, b in zip(zs, bounds)) for zs in paths) / len(paths)


def calibrated_bounds(looks: int, alpha: float, rng: random.Random,
                      n: int) -> list[float]:
    """
    O'Brien-Fleming-type (Lan-DeMets) boundaries with look correlation included.

    Each boundary is set so the cumulative probability of having crossed by
    that look equals the spending function's alpha(t) exactly, on simulated
    null paths. This is the quantity the closed-form increment rule
    approximates; recursive numerical integration computes the same thing
    without simulation error.
    """
    null = z_paths(rng, n, looks, 0.0)
    alive = list(range(n))
    bounds: list[float] = []
    for k in range(looks):
        target = sequential.spend_obrien_fleming((k + 1) / looks, alpha)
        crossed_so_far = n - len(alive)
        need = int(round(target * n)) - crossed_so_far
        if need <= 0:
            bounds.append(float("inf"))
            continue
        vals = sorted((null[i][k] for i in alive), reverse=True)
        b = vals[min(need, len(vals) - 1)]
        bounds.append(b)
        alive = [i for i in alive if null[i][k] <= b]
    return bounds


# ---------------------------------------------------------------------------
# [3] the market-conditioned fit
# ---------------------------------------------------------------------------

def simulate_market(rng: random.Random, n: int, a: float, b: float):
    qs, ys = [], []
    for _ in range(n):
        q = min(0.97, max(0.03, rng.betavariate(2, 2)))
        p = 1.0 / (1.0 + math.exp(-(a + b * math.log(q / (1 - q)))))
        qs.append(q)
        ys.append(1 if rng.random() < p else 0)
    return qs, ys


def logistic_mle(qs: list[float], ys: list[int], iters: int = 50) -> tuple[float, float]:
    """Newton-Raphson maximum likelihood for logit(p) = a + b·logit(q)."""
    xs = [math.log(q / (1 - q)) for q in qs]
    a, b = 0.0, 1.0
    for _ in range(iters):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for x, y in zip(xs, ys):
            p = 1.0 / (1.0 + math.exp(-(a + b * x)))
            r, w = y - p, p * (1 - p)
            g0 += r
            g1 += r * x
            h00 += w
            h01 += w * x
            h11 += w * x * x
        det = h00 * h11 - h01 * h01
        da = (h11 * g0 - h01 * g1) / det
        db = (h00 * g1 - h01 * g0) / det
        a, b = a + da, b + db
        if abs(da) + abs(db) < 1e-10:
            break
    return a, b


# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--seed", type=int, default=20261217)
    args = ap.parse_args()
    scale = 0.2 if args.quick else 1.0
    rng = random.Random(args.seed)

    print("=" * 76)
    print("PHASE 3 GATE CALIBRATION")
    print("=" * 76)

    trials = int(6000 * scale)
    print(f"\n[1] Twelve regimes, true effect zero, {trials} trials\n")
    print(f"{'regime effects':>16}{'v2 percentile bootstrap':>26}{'t(11) interval':>16}"
          f"{'spine regime_t_test':>21}")
    for dist in ("normal", "skewed"):
        pct, tint, lib = regime_fpr(trials, 12, dist, 400, rng)
        se = math.sqrt(pct * (1 - pct) / trials)
        se_l = math.sqrt(max(lib * (1 - lib), 1e-12) / trials)
        print(f"{dist:>16}{pct:>19.2%} ±{se:.2%}{tint:>16.2%}{lib:>14.2%} ±{se_l:.2%}")
    print("\n  Nominal is 2.5%. The percentile bootstrap of twelve means is too")
    print("  narrow for symmetric regime effects, which is the case the gate")
    print("  must not get wrong: it uses n rather than n-1 and normal-shaped")
    print("  quantiles where eleven degrees of freedom call for t. The current")
    print("  gate (spine regime_t_test) is the t test, and is exact for normal")
    print("  regime effects and conservative for skewed ones.")

    paths_n = int(40000 * scale)
    cal_n = int(200000 * scale)
    drift = 1.96 + 0.8416
    print(f"\n[2] Sequential schedule, one-sided, {paths_n} paths per cell\n")
    print(f"{'looks':>6}  {'procedure':<44}{'FPR':>8}{'power':>8}{'last z':>8}")
    for looks in (10, 52):
        null = z_paths(rng, paths_n, looks, 0.0)
        alt = z_paths(rng, paths_n, looks, drift)
        rows = [
            ("single final test, z = 1.96", [float("inf")] * (looks - 1) + [1.96]),
            ("v2 increment rule, alpha 0.05 (v2 default)",
             v2_increment_bounds(looks, 0.05)),
            ("v2 increment rule, alpha 0.025", v2_increment_bounds(looks, 0.025)),
            ("spine exact (recursive integration), 0.025",
             [lk.z_threshold for lk in sequential.schedule(looks, 0.025)]),
            ("cross-check: simulation-calibrated, 0.025",
             calibrated_bounds(looks, 0.025, rng, cal_n)),
        ]
        for name, bounds in rows:
            print(f"{looks:>6}  {name:<44}{crossing_rate(null, bounds):>8.2%}"
                  f"{crossing_rate(alt, bounds):>8.1%}{bounds[-1]:>8.2f}")
    print("\n  Power is at the effect a single final test detects 80% of the time.")

    print("\n[3] Market-conditioned fit on simulated markets\n")
    print(f"{'true b':>7}{'n':>7}{'v2 least squares':>18}{'spine (MLE)':>13}"
          f"{'se':>7}{'cross-check MLE':>17}")
    for b_true in (1.0, 0.7, 1.4):
        for n in (200, 5000):
            qs, ys = simulate_market(rng, n, 0.0, b_true)
            b_v2 = v2_least_squares(qs, ys)
            fit = models.fit_market_conditioned(qs, ys, ridge=0.0)
            _, b_mle = logistic_mle(qs, ys)
            print(f"{b_true:>7.1f}{n:>7}{b_v2:>18.2f}{fit.b:>13.2f}{fit.se_b:>7.2f}"
                  f"{b_mle:>17.2f}")
    print("\n  A calibrated market has b = 1. v2's estimator reported ~2.8 there,")
    print("  and did not converge as n grew, so it read every market as badly")
    print("  under-confident and pushed the conditioned forecast toward 0 and 1.")
    print("  The current fit agrees with the independent MLE to the printed digits.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
