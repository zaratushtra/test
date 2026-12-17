#!/usr/bin/env python3
"""
The numerical instruments, checked against values nobody in this repository
chose: published quantiles, published group-sequential boundaries, closed-form
identities, and Monte Carlo error rates.

Protocol v3 Phase 2b says the instrument corrections are done when each moves to
ENFORCED with a test *and* the error rates come out nominal. This suite is the
second half for the pieces that can be checked in seconds; the slower
simulations live in phase1/gate_calibration.py.

Run: python3 tests/test_stats.py
Stdlib only.
"""

from __future__ import annotations

import math
import os
import random
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from spine import anytime, scoring, sequential, stats  # noqa: E402
from spine.scoring import Observation  # noqa: E402

PASS, FAIL = [], []


def ok(label, cond, detail=""):
    (PASS if cond else FAIL).append(label)
    print(f"  {'PASS' if cond else 'FAIL'}  {label}"
          f"{('  [' + str(detail) + ']') if detail and not cond else ''}")


def raises(fn, exc=Exception, contains=""):
    try:
        fn()
        return False
    except exc as e:
        return contains in str(e)
    except Exception:
        return False


def close(a, b, tol):
    return abs(a - b) <= tol


def main() -> int:
    print("=" * 76)
    print("SPINE NUMERICAL INSTRUMENTS")
    print("=" * 76)

    # ------------------------------------------------------------ normal
    print("\n[1] Normal quantiles, to full double precision\n")
    for p, ref in [(0.975, 1.959963984540054), (0.999, 3.090232306167813),
                   (0.8, 0.8416212335729143), (0.025, -1.959963984540054),
                   (1e-10, -6.361340902404056), (0.5, 0.0)]:
        ok(f"Phi^-1({p}) = {ref}", close(stats.norm_ppf(p), ref, 1e-12),
           stats.norm_ppf(p))
    ok("ppf and cdf round-trip across the range",
       all(close(stats.norm_cdf(stats.norm_ppf(p)), p, 1e-14 + 1e-12 * p)
           for p in (1e-8, 0.01, 0.3, 0.7, 0.99)))
    ok("a quantile outside (0, 1) is refused",
       raises(lambda: stats.norm_ppf(1.0), stats.StatsError))

    # ------------------------------------------------------------ t
    print("\n[2] Student t: the distribution the gate now uses\n")
    for p, df, ref in [(0.975, 1, 12.706204736174705), (0.975, 11, 2.200985160082949),
                       (0.95, 30, 1.697260886593781), (0.9, 5, 1.475884048824481)]:
        ok(f"t_{df}({p}) = {ref:.6f}", close(stats.t_ppf(p, df), ref, 1e-9),
           stats.t_ppf(p, df))
    ok("P(T_10 > 2) = 0.0366940", close(stats.t_sf(2.0, 10), 0.03669401738537, 1e-12))
    ok("the t tail is symmetric", close(stats.t_cdf(-1.3, 7), stats.t_sf(1.3, 7), 1e-15))
    ok("t tends to the normal as df grows",
       close(stats.t_ppf(0.975, 1e7), 1.959963984540054, 1e-5))
    ok("lower quantiles are negatives of upper ones",
       close(stats.t_ppf(0.025, 11), -stats.t_ppf(0.975, 11), 1e-12))
    ok("non-positive df is refused",
       raises(lambda: stats.t_sf(1.0, 0), stats.StatsError))
    ok("a t quantile outside (0, 1) is refused",
       raises(lambda: stats.t_ppf(0.0, 5), stats.StatsError))

    # ------------------------------------------------------------ beta, gamma
    print("\n[3] Incomplete beta and gamma\n")
    ok("I_x(1, 1) = x", close(stats.betainc(1, 1, 0.37), 0.37, 1e-14))
    ok("I_0.4(2, 3) = 0.5248", close(stats.betainc(2, 3, 0.4), 0.5248, 1e-13))
    ok("I_x(a, b) = 1 - I_(1-x)(b, a)",
       close(stats.betainc(2.5, 4, 0.3), 1 - stats.betainc(4, 2.5, 0.7), 1e-14))
    ok("betainc refuses non-positive shapes",
       raises(lambda: stats.betainc(0, 1, 0.5), stats.StatsError))
    ok("a continued fraction that has not converged says so rather than guessing",
       raises(lambda: stats.betainc(50, 50, 0.5, max_iter=1), stats.StatsError,
              "did not converge"))
    ok("P(1, x) = 1 - e^-x", close(stats.gammainc(1, 2.3), 1 - math.exp(-2.3), 1e-14))
    ok("Gamma(3, rate 1/2) is chi-square(6): its 90% quantile is 10.6446",
       close(stats.gamma_ppf(0.9, 3, 0.5), 10.644640675668422, 1e-8))
    ok("Gamma(1, 1) median is log 2", close(stats.gamma_ppf(0.5, 1, 1), math.log(2), 1e-10))
    ok("gammainc refuses a non-positive shape",
       raises(lambda: stats.gammainc(0, 1.0), stats.StatsError))
    ok("the incomplete-gamma series reports non-convergence",
       raises(lambda: stats.gammainc(5, 1.0, max_iter=1), stats.StatsError, "series"))
    ok("...and so does its continued fraction",
       raises(lambda: stats.gammainc(2, 30.0, max_iter=1), stats.StatsError,
              "continued fraction"))
    ok("a gamma quantile outside (0, 1) is refused",
       raises(lambda: stats.gamma_ppf(1.0, 1, 1), stats.StatsError))
    ok("a gamma with non-positive parameters is refused",
       raises(lambda: stats.gamma_ppf(0.5, 0, 1), stats.StatsError))

    # ------------------------------------------------------------ logistic
    print("\n[4] Penalised logistic regression\n")
    rng = random.Random(7)
    xs = [rng.uniform(-3, 3) for _ in range(3000)]
    ys = [1 if rng.random() < 1 / (1 + math.exp(-(0.3 + 1.2 * x))) else 0 for x in xs]
    fit = stats.logistic_fit([[1.0, x] for x in xs], ys)
    grad = [sum((y - 1 / (1 + math.exp(-(fit.coef[0] + fit.coef[1] * x)))) * r
                for x, y, r in zip(xs, ys, (1.0,) * len(xs))),
            sum((y - 1 / (1 + math.exp(-(fit.coef[0] + fit.coef[1] * x)))) * x
                for x, y in zip(xs, ys))]
    ok("the unpenalised fit solves the score equations", max(map(abs, grad)) < 1e-6,
       grad)
    ok("...and recovers the generating coefficients within 3 SE",
       abs(fit.coef[0] - 0.3) < 3 * fit.se[0] and abs(fit.coef[1] - 1.2) < 3 * fit.se[1],
       (fit.coef, fit.se))
    heavy = stats.logistic_fit([[1.0, x] for x in xs[:20]], ys[:20], penalty=1e6,
                               center=[0.0, 1.0])
    ok("an overwhelming penalty returns its centre, not zero",
       close(heavy.coef[0], 0.0, 1e-3) and close(heavy.coef[1], 1.0, 1e-3), heavy.coef)
    off = stats.logistic_fit([[1.0]] * 2000, [1 if rng.random() < 0.7 else 0
                                              for _ in range(2000)],
                             offset=[0.5] * 2000)
    ok("an offset shifts the linear predictor",
       close(off.coef[0] + 0.5, math.log(0.7 / 0.3), 0.15), off.coef)
    ok("separable outcomes are refused, not fitted to infinity",
       raises(lambda: stats.logistic_fit([[1.0, x] for x in (-2, -1, 1, 2)],
                                         [0, 0, 1, 1]), stats.StatsError, "separable"))
    ok("an iteration budget that runs out is reported",
       raises(lambda: stats.logistic_fit([[1.0, x] for x in xs], ys, max_iter=1),
              stats.StatsError, "did not converge"))
    ok("collinear columns are refused as singular",
       raises(lambda: stats.logistic_fit([[1.0, 1.0]] * 10, [0, 1] * 5),
              stats.StatsError, "singular"))
    ok("mismatched rows and outcomes are refused",
       raises(lambda: stats.logistic_fit([[1.0]], [0, 1]), stats.StatsError))
    ok("non-binary outcomes are refused",
       raises(lambda: stats.logistic_fit([[1.0]] * 2, [0, 2]), stats.StatsError))
    ok("a negative penalty is refused",
       raises(lambda: stats.logistic_fit([[1.0]] * 2, [0, 1], penalty=-1),
              stats.StatsError))

    # ------------------------------------------------------------ PAV, Wilson
    print("\n[5] Isotonic regression and the Wilson interval\n")
    ok("PAV pools adjacent violators",
       stats.pav([1, 2, 3, 4, 5], [1, 3, 2, 4, 3.5]) == [1.0, 2.5, 2.5, 3.75, 3.75])
    xs2 = [rng.random() for _ in range(300)]
    ys2 = [1.0 if rng.random() < x else 0.0 for x in xs2]
    iso = stats.pav(xs2, ys2)
    order = sorted(range(300), key=lambda i: xs2[i])
    ok("the fit is non-decreasing in x",
       all(iso[a] <= iso[b] + 1e-15 for a, b in zip(order, order[1:])))
    ok("...and preserves the mean, as a least-squares projection must",
       close(statistics.fmean(iso), statistics.fmean(ys2), 1e-12))
    ok("tied forecasts receive one value",
       len(set(stats.pav([0.3, 0.3, 0.3], [1.0, 0.0, 1.0]))) == 1)
    ok("PAV refuses mismatched lengths",
       raises(lambda: stats.pav([1.0], [1.0, 2.0]), stats.StatsError))
    lo, hi = stats.wilson(5, 10)
    ok("Wilson(5/10) = [0.2366, 0.7634]", close(lo, 0.2365931, 1e-6)
       and close(hi, 0.7634069, 1e-6), (lo, hi))
    ok("Wilson refuses k > n", raises(lambda: stats.wilson(3, 2), stats.StatsError))

    # ------------------------------------------------------------ boundaries
    print("\n[6] Group-sequential boundaries, against published values\n")
    # Lan-DeMets O'Brien-Fleming spending, one-sided alpha 0.025, equally
    # spaced; values as tabulated by Jennison & Turnbull (2000) and reproduced
    # by gsDesign's sfLDOF.
    for k, ref in [(3, (3.7103, 2.5114, 1.9930)),
                   (5, (4.8769, 3.3569, 2.6803, 2.2898, 2.0310))]:
        got = [lk.z_threshold for lk in sequential.schedule(k, 0.025)]
        ok(f"K={k} boundaries match to 2e-4",
           all(close(g, r, 2e-4) for g, r in zip(got, ref)), got)
    one = sequential.schedule(1, 0.025)[0]
    ok("a single look is the fixed test, z = 1.96", close(one.z_threshold, 1.959964, 1e-5))
    ok("its nominal p is alpha", close(sequential.nominal_p(one.z_threshold), 0.025, 1e-7))
    ok("a look that spends nothing has an infinite boundary and nominal p 0",
       math.isinf(sequential.boundary([], 1e-6, 0.025)) and
       sequential.nominal_p(float("inf")) == 0.0)

    # The realised error rate, by simulation of Brownian looks. This is the
    # property the increment rule lacked: exactness, not just validity.
    fr = [0.2, 0.45, 0.7, 1.0]
    sch = sequential.schedule(4, 0.025, fractions=fr)
    sim = random.Random(20261217)
    trials, hits = 40000, 0
    for _ in range(trials):
        s, t_prev = 0.0, 0.0
        for lk in sch:
            s += sim.gauss(0, math.sqrt(lk.information_fraction - t_prev))
            t_prev = lk.information_fraction
            if s / math.sqrt(t_prev) >= lk.z_threshold:
                hits += 1
                break
    rate = hits / trials
    se = math.sqrt(0.025 * 0.975 / trials)
    ok(f"unequal looks at {fr}: false-positive rate {rate:.4f} is 0.025 within 3 SE",
       abs(rate - 0.025) < 3 * se, (rate, se))
    print(f"        boundaries {' '.join(f'{lk.z_threshold:.3f}' for lk in sch)}; "
          f"simulated FPR {rate:.4f} ({trials} paths)")

    ok("a look must add information",
       raises(lambda: sequential.boundary([(0.5, 2.9)], 0.5, 0.025),
              sequential.SequentialError, "must add information"))
    ok("earlier looks must be in increasing order",
       raises(lambda: sequential.boundary([(0.5, 2.9), (0.4, 3.0)], 0.8, 0.025),
              sequential.SequentialError, "increasing"))
    ok("a one-sided alpha of 0.5 or more is refused",
       raises(lambda: sequential.boundary([], 1.0, 0.5), sequential.SequentialError))
    ok("an information fraction above 1 is refused",
       raises(lambda: sequential.boundary([], 1.2, 0.025), sequential.SequentialError))
    ok("boundary() refuses an unknown spending function itself",
       raises(lambda: sequential.boundary([], 1.0, 0.025, "made_up"),
              sequential.SequentialError))
    ok("fractions must be one per look",
       raises(lambda: sequential.schedule(3, 0.025, fractions=[0.5, 1.0]),
              sequential.SequentialError))
    ok("O'Brien-Fleming spending at t outside (0, 1] is refused",
       raises(lambda: sequential.spend_obrien_fleming(0.0, 0.025),
              sequential.SequentialError))
    ok("an internal quantile outside (0, 1) is refused",
       raises(lambda: sequential._norm_ppf(0.0), sequential.SequentialError))

    # ------------------------------------------------------------ regime t
    print("\n[7] The regime-level t test holds its level at twelve regimes\n")
    sim = random.Random(5)
    trials, t_hits, b_hits = 1500, 0, 0
    for _ in range(trials):
        obs = []
        for g in range(12):
            shock = sim.gauss(0, 0.03)              # shared within the regime
            for i in range(8):
                # Outcome 0 against a 0.5 benchmark: diff = 0.25 - p^2, so
                # p = sqrt(0.25 - d) gives a paired difference of exactly d,
                # whose mean is zero. The null holds exactly.
                d = shock + sim.gauss(0, 0.03)
                obs.append(Observation(p=math.sqrt(0.25 - d), outcome=0,
                                       p_base=0.5, regime_id=f"r{g}"))
        test = scoring.regime_t_test(obs)
        t_hits += test.p_one_sided <= 0.025
        b_hits += scoring.regime_bootstrap_ci(obs, resamples=300,
                                              seed=sim.randrange(10**9)).lower > 0
    t_rate, b_rate = t_hits / trials, b_hits / trials
    se = math.sqrt(0.025 * 0.975 / trials)
    ok(f"t on 11 df: one-sided false-positive rate {t_rate:.3f} is 0.025 within 3 SE",
       abs(t_rate - 0.025) < 3 * se, t_rate)
    ok(f"...while the percentile bootstrap runs hot ({b_rate:.3f}), which is F1",
       b_rate > t_rate, (b_rate, t_rate))
    ok("the t test refuses below twelve regimes",
       raises(lambda: scoring.regime_t_test(obs[:8 * 11]), scoring.ScoringError))
    ok("...and on nothing at all",
       raises(lambda: scoring.regime_t_test([]), scoring.ScoringError))
    flat = [Observation(0.6, 1, 0.5, f"r{g}") for g in range(12)]
    ok("identical regime means are handled without dividing by zero",
       scoring.regime_t_test(flat).p_one_sided == 0.0)
    print(f"        t: {t_rate:.3f}   bootstrap: {b_rate:.3f}   nominal 0.025")

    # ------------------------------------------------------------ CORP
    print("\n[8] CORP decomposition: exact, and bin-free\n")
    o2 = [Observation(p, 1 if sim.random() < p else 0, 0.5, "r")
          for p in (sim.random() for _ in range(500))]
    c = scoring.corp_decomposition(o2)
    ok("S = MCB - DSC + UNC with no residual",
       close(c["mcb"] - c["dsc"] + c["unc"], c["brier"], 1e-14))
    ok("MCB and DSC are non-negative", c["mcb"] >= 0 and c["dsc"] >= 0, c)
    perfect = [Observation(o.p, o.outcome, 0.5, "r") for o in o2]
    recal = stats.pav([o.p for o in perfect], [float(o.outcome) for o in perfect])
    o3 = [Observation(min(max(r, 1e-6), 1 - 1e-6), o.outcome, 0.5, "r")
          for r, o in zip(recal, perfect)]
    ok("a forecast that is already its own PAV recalibration has MCB = 0",
       close(scoring.corp_decomposition(o3)["mcb"], 0.0, 1e-12))
    ok("CORP refuses an empty record",
       raises(lambda: scoring.corp_decomposition([]), scoring.ScoringError))
    ok("a calibration slope is not identified with one outcome class",
       scoring.calibration_slope([Observation(0.3, 1, 0.5, "r")] * 5) is None)

    # ------------------------------------------------------------ anytime
    print("\n[9] The confidence sequence is valid at every time at once\n")
    sim = random.Random(9)

    def ever_miscovers(n, drift):
        diffs, cms = [], []
        prev = 0.0
        for _ in range(n):
            m = (0.1 if prev > 0 else -0.05) if drift else 0.02
            d = m + sim.choice((-0.3, 0.3))
            diffs.append(d)
            cms.append(m)
            prev = d
        run = 0.0
        for t, (lo, hi) in enumerate(anytime.path(diffs, 0.05), start=1):
            run += cms[t - 1]
            if not lo <= run / t <= hi:
                return True
        return False

    for drift in (False, True):
        trials = 250
        miss = sum(ever_miscovers(1500, drift) for _ in range(trials)) / trials
        ok(f"{'conditional means that depend on the past' if drift else 'constant mean'}: "
           f"ever-miscoverage {miss:.3f} <= 0.05 over 1500 continuous looks",
           miss <= 0.05 + 3 * math.sqrt(0.05 * 0.95 / trials), miss)
    cs = anytime.confidence_sequence([0.2] * 400)
    ok("a consistent advantage is detected (lower bound above zero)", cs.benefit, cs)
    ok("...and a consistent loss is flagged as harm",
       anytime.confidence_sequence([-0.2] * 400).harm)
    ok("differences outside [-1, 1] are refused",
       raises(lambda: anytime.confidence_sequence([1.5]), anytime.AnytimeError))
    ok("an empty sequence is refused",
       raises(lambda: anytime.confidence_sequence([]), anytime.AnytimeError))
    ok("alpha outside (0, 1) is refused",
       raises(lambda: anytime.confidence_sequence([0.1], alpha=1.0), anytime.AnytimeError))
    ok("the raw path refuses a rescaled value outside [0, 1]",
       raises(lambda: anytime.path([3.0]), anytime.AnytimeError))

    print("\n" + "=" * 76)
    print(f"{len(PASS)}/{len(PASS) + len(FAIL)} checks passed")
    if FAIL:
        print("\nFAILED:")
        for f_ in FAIL:
            print(f"  - {f_}")
    print("=" * 76)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
