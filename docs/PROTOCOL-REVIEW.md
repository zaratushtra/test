# Review of the SPINE v2 protocol

**Date:** 17 Dec 2026
**Subject:** `docs/history/SPINE-DESIGN-V2.md` (formerly at the repository root), at commit `4da2893`
**Outcome:** superseded by `SPINE-PROTOCOL-V3.md`. Every finding below has a disposition there,
cited by requirement ID. **Implemented** the same day as Phase 2b: every finding on the evaluation
path is closed and tested (§6), and the methods were checked against current literature (§4).

---

## 1. Verdict

v2's organising ideas hold up: the three propositions (§1), the regime argument (§3.2),
point-in-time retrieval (§8), the paper-only posture (§2.1), and "enforce, don't assert" as a
working rule. The schema and the integrity layer do what the document says they do. That part was
checked, as of `4da2893`, by 1,220 tests and two interop harnesses.

**The weak part is the instrument that gives the verdict.** Every Phase 3 output passes through
the regime bootstrap, the sequential schedule and the market-conditioned model. Measured against
cases where the right answer is known, all three are off:

| | v2 says | measured | consequence |
|---|---|---|---|
| False-positive rate of the gate at 12 regimes | 4.0% "(nominal)" | **4.53% ± 0.27%** against a nominal 2.5% | the gate fires on noise almost twice as often as stated |
| Power of the sequential schedule, weekly for a year | "keeping full power" | **56.7%**, against 79.8% for one final test | a real edge is missed more than four times in ten |
| Slope of the market-conditioned fit on a calibrated market | (not stated) | **2.80** at n = 5,000; the true slope is 1 | the P2 instrument reads every market as badly under-confident |

None of the three has done harm yet, because no live look has been recorded. **They are cheap to
fix now and expensive to fix after the first look**, because changing a gate after looking at data
is the freedom alpha spending exists to remove (v2 §12).

The second weakness is structural. v2 mixes normative content with the history of how each rule
was found, so no requirement has an identity. You can't tell from the document which rules the
code enforces, which it only partly enforces, and which exist only in prose. That is the same
failure v2 itself found three times: in §9.1 (anchoring), §12 (sequential testing) and §5.5 (the
coordination penalty).

---

## 2. Method

1. Read v2 in full and listed every quantitative claim and every "is enforced" claim.
2. Checked each claim against the code at `4da2893`: the schema, the `spine/` module that is meant
   to enforce it, and the test that is meant to check it.
3. For the statistical instruments, simulated cases where the right answer is known and measured
   the instrument against it. All figures come from `phase1/gate_calibration.py` (stdlib, seed
   20261217, about 30 seconds). Running it reproduces them exactly.

Severity:

- **Critical**: the evaluation verdict would be wrong in a way nobody would see.
- **Major**: a stated discipline isn't enforced, or a quantity is ill-defined.
- **Minor**: stale or contradictory text.

---

## 3. Findings

### Critical: the evaluation instrument

**F1. The regime-level gate is anti-conservative at the regime count it requires.**
`scoring.regime_bootstrap_ci` takes a percentile bootstrap of k = 12 regime means and fires when
the 2.5th percentile clears zero. v2 §3.2 reports 4.0% "(nominal)" from 200 trials. A 95% interval
on 8/200 runs from about 1.7% to 7.7%, so that run could not distinguish 4% from 2.5%. At 6,000
trials:

| regime effects | percentile bootstrap | t(11) on regime means |
|---|---|---|
| symmetric (normal) | **4.53% ± 0.27%** | 2.25% |
| right-skewed | 1.83% | 0.40% |

The bootstrap of a mean of twelve values is too narrow. It uses the plug-in variance (n rather
than n − 1) and normal-shaped tails where eleven degrees of freedom call for t. `evaluate()`
inherits the error twice: it turns the bootstrap interval into a standard error by dividing the
width by 2 × 1.96, then applies the sequential threshold to that standard error.
*Disposition:* **R-EVAL-2.** Use a t reference with k − 1 degrees of freedom on regime means. Keep
the bootstrap as a reported sensitivity check, never as the gate.

**F2. The sequential schedule spends the wrong budget and wastes most of what it spends.**
Two separate problems:

- *Budget.* v2 §3.1 sets the gate at one-sided 2.5% and corrects v1's power coefficient on exactly
  that basis. But `evaluate.declare_plan` defaults to `alpha = 0.05`, and `sequential.schedule`
  spends it one-sided. §12 then compares the final threshold to "a nominal one-sided 1.645", the
  5% level §3.1 had just rejected.
- *Boundaries.* Each look's threshold is `Φ⁻¹(1 − Δα_k)`, computed from that look's increment of
  alpha alone. Successive looks share most of their data, so this is a Bonferroni-style bound. It
  is safe, but it is not O'Brien–Fleming.

Measured at the effect a single final test detects 80% of the time:

| looks | procedure | FPR | power |
|---|---|---|---|
| 10 | as implemented, α = 0.05 (default) | 2.07% | 74.1% |
| 10 | correlation-aware Lan–DeMets OBF, α = 0.025 | 2.49% | 78.4% |
| 52 | as implemented, α = 0.05 (default) | 0.68% | **56.7%** |
| 52 | correlation-aware Lan–DeMets OBF, α = 0.025 | 2.44% | 77.8% |
| — | single final test, z = 1.96 | 2.5% | 80% |

v2's "O'Brien-Fleming gives 1.1% at 52 looks while keeping full power" was measured at a true
effect of 0.5 SD with up to 624 observations. At that size every procedure has power near 100%,
so the measurement could not show any loss.
*Disposition:* **R-EVAL-3.** Set one-sided α = 0.025 in total and compute boundaries with the
correlation between looks included. Measure information fraction in completed regimes, not look
count, because the regime is the unit of inference.

**F3. The P2 gate is measured against the wrong benchmark.**
§1 defines P2 as "beyond what the price already reflects". The gate's skill score is computed
against `p_base`, which is the reference-class baseline in every caller (`tests/test_e2e.py`).
Beating a base rate is evidence that the model knows something. It is not evidence that the model
knows something the market doesn't. `ablation.beats_market` compares against the price, but it
is an ablation: it has no declared plan, no alpha and no gate.
*Disposition:* **R-EVAL-5.** The primary P2 estimand is the paired Brier difference against the
contemporaneous market price at the same information cutoff. Skill against the base rate becomes
a secondary readout.

**F4. The market-conditioned estimator is not a valid estimator.**
`models.fit_market_conditioned` fits `logit(p) = a + b·logit(q)` by least squares against
`logit(0.999)` and `logit(0.001)` stand-ins for the outcomes. The fitted slope depends on that
arbitrary constant and doesn't converge as data grows:

| true b | n | as implemented | logistic MLE |
|---|---|---|---|
| 1.0 | 5,000 | **2.80** | 1.05 |
| 0.7 | 5,000 | 1.98 | 0.65 |
| 1.4 | 5,000 | 3.30 | 1.41 |

v2 §15 names this model as the check for the most likely scientific failure, priced-in evidence.
As implemented, it would report that every market is badly under-confident.
*Disposition:* **R-MKT-1.** Use penalised maximum likelihood (logistic), with the penalty centred
at (a, b) = (0, 1), fitted only on the training partition (§8.3).

### Major: disciplines stated, not enforced

**F5. The horizon-class minimum width is set by the forecaster.** v2 §5.1 says horizon class sets
a minimum interval width. The schema checks `p_hi − p_lo ≥ min_width_bp`, but `min_width_bp` is a
column supplied by the caller with `CHECK (min_width_bp >= 0)`, and `forecasts` doesn't carry the
horizon class. `tests/test_e2e.py` registers a forecast with `min_width_bp = 0`. As a result, the
floor is whatever the forecaster declares.
*Disposition:* **R-PROB-3.** Floors come from a registered table keyed by the proposition's
horizon class, and the schema checks against that table.

**F6. The interval has no defined meaning.** `[p_lo, p_hi]` has no nominal coverage, yet it
drives the conservative EV (§10.2), sizing (§11.2) and a "coverage" metric in §12 that is never
defined. Moving from one method to another can therefore change decisions without anything
recording that the interval now means something different.
*Disposition:* **R-PROB-4.** `uncertainty_method` comes from a closed vocabulary, and each method
registers its nominal coverage and what that coverage is coverage *of*.

**F7. λ is applied twice, and total evidence influence is unbounded.** `evidence.record_effect`
folds λ into the capped `final_contribution`. `models.independent_forecast` then multiplies the
sum of those capped contributions by λ again. Any λ > 1 therefore breaches the per-claim cap,
which is the exact failure that made v1's 4.5:1 limit fictional (v2 §6). It is dormant only
because both defaults are 1.0. Separately, nothing bounds the sum: twenty capped claims move a
forecast twenty caps.
*Disposition:* **R-EVD-3** (apply λ exactly once, inside the cap) and **R-EVD-4** (a declared
total budget per forecast).

**F8. The hazard estimator mixes two models.** `RefClass.hazard` computes
`(k + α)/(E + α + β)` and reuses the Beta(α, β) prior that was fitted as a *probability*. The
conjugate rate estimator is Gamma–Poisson, `(k + a)/(E + b)`, with `b` in exposure units. Under
the current form the prior's weight depends on the unit chosen (weeks or years), which §5.3 says
must not change the answer. The interval is a normal approximation, which is poor at the small k
reference classes have.
*Disposition:* **R-REF-2.**

**F9. EV ignores the payout state that v2 itself documents.** §10.1 records that an
"Unknown/50-50" resolution pays $0.50, but `expected_value_bp` values a YES share at `p_lo`
regardless. For families with a material void or dispute rate the EV is wrong in a known
direction.
*Disposition:* **R-DEC-2.**

**F10. P1 and P3 have no gate.** Only P2 has an estimand, a test and a threshold. P1's
"false-corroboration rate" has no audit procedure, sample size or threshold. P3 has no estimand
at all. v2 §1 says the three propositions "each need their own evidence", but the evaluation
programme collects that evidence for only one of them.
*Disposition:* **R-P1-1, R-P3-1.**

**F11. There is no multiplicity control.** P2, P3 and the ablations (§12: "Ablations are the
point") are all tested on the same record with no stated familywise rule.
*Disposition:* **R-EVAL-11.** P2 then P3 as a fixed sequence at the full α. Ablations are
exploratory, reported with intervals, and never gate.

**F12. There is no futility rule.** The schedule can stop only for success, while §15 lists six
ways the project could fail. Nothing lets a clearly null record end early, which runs against
§13's own principle that cheap early endings are the point.
*Disposition:* **R-EVAL-10.** A non-binding futility rule. Because it is non-binding, it doesn't
spend alpha.

**F13. The eligible sample and the decision times are informal.** "A predefined eligible sample"
is not a definition. Without a fixed decision schedule, *when* a forecast is made becomes a free
choice correlated with the news, which is selection on the timing axis.
*Disposition:* **R-EVAL-6.**

**F14. Exclusions are unbounded.** Void and disputed outcomes are correctly excluded from Brier
scoring. But a high exclusion rate is itself selection, and `ScoringRun.exclusion_rate` is
reported without ever being checked.
*Disposition:* **R-EVAL-7.**

### Minor: stale or contradictory text

**F15.** Each item below was checked against the code or against the document itself.

- The header gives per-suite counts (36/36, 33/33, 67/67, 43/43) two lines above a total
  (1,220 / 23 suites) that contradicts them.
- §9 says "20 STRICT tables" and "36/36 passing". The schema has 31 tables, 2 views and 23
  triggers, and its probe suite runs 51/51.
- §13c says "23 of 31 are `declared`". The registry holds 36, of which 28 are `declared`, 4
  `derived`, 3 `external` and 1 `measured`.
- §13 says "Phase 5 is the terminal phase" with no Phase 5 in the table. §13b calls order
  placement "a Phase 6 concern behind the jurisdiction gate", which contradicts §2.1: live trading
  re-enters scope "never by passing a gate in this document".
- §13b says "FRED is lower priority than §13 implies". §13 doesn't mention FRED.
- §12 compares the final threshold to "nominal one-sided 1.645". The gate's level is 1.96 (§3.1).
- §11.1 specifies halt semantics for resting orders and reconciliation, which §2.1 says aren't
  built. The text doesn't say which parts apply under the paper posture.

*Disposition:* v3 quotes no counts that a test doesn't check, scopes §11.1 to paper and live, and
renumbers the roadmap.

### Found during implementation

**F16. A forecast whose label was not yet available was never scored.** `score_all` wrote a
`label_not_available` exclusion row for a forecast whose resolution was not yet visible at the
scoring time, and later passes skipped any forecast that already had a row. In a fixture of 24
forecasts scored once early and again after resolution, 19 stayed excluded for good. An exclusion
that is permanent by accident is selection, which F14 is about. *Disposition:* such rows are no
longer written; the forecast stays pending, its regime counts as incomplete (R-EVAL-3), and the
slice accounting reports it as pending rather than excluded (R-EVAL-7).

**F17. Two test fixtures carried a fixed calendar date.** `tests/test_venue.py` and
`tests/test_serve.py` used a market end date of 28 Sep 2026. Once that date passed, the zone
screen correctly dropped the markets and the suites failed for a reason unrelated to the code under
test. *Disposition:* the fixtures use a date nine days ahead of the run. A test that depends on the
wall clock has to compute its dates.

---

## 4. Literature check

Before implementing, each method was checked against current published practice. Where the
literature offers a better instrument, v3 uses it; where it confirms the choice, it is cited in the
protocol's §17.

| question | current practice | v3 |
|---|---|---|
| Inference with 12–30 clusters | t on G − 1 df as the reference distribution; wild-cluster bootstrap as a check; avoid asymptotic normal and percentile bootstraps (MacKinnon, Nielsen & Webb 2023) | t on k − 1 df decides; percentile bootstrap kept as sensitivity only (R-EVAL-2) |
| Interim looks | Lan–DeMets spending with boundaries by recursive integration (Armitage et al. 1969; Jennison & Turnbull 2000) | exact boundaries, computed from the looks actually recorded (R-EVAL-3) |
| Comparing forecasters continuously | anytime-valid confidence sequences and e-processes for the score difference, valid under optional stopping with no independence assumption (Choe & Ramdas 2024; Henzi & Ziegel 2022; Waudby-Smith & Ramdas 2024) | added as a harm monitor, never a pass (R-EVAL-14, protocol §3.7). Using it as the primary gate would change the estimand away from the regime mean, so it does not decide P2 |
| Reliability diagrams | CORP: isotonic recalibration with an exact score decomposition, no binning choice (Dimitriadis, Gneiting & Jordan 2021) | reported beside the ten-bin terms (R-EVAL-9) |
| Market calibration | slopes depend on horizon and domain; politics markets under-confident at long horizons (Le 2026); favourite–longshot evidence conflicts by domain | market recalibration per horizon tier (R-MKT-2, specified); market's own slope reported beside the forecast's |
| Evaluating LLM-assisted forecasters | date-filtered retrieval leaks the future (Paleka et al. 2025; El Lahib et al. 2026); replay against frozen archives and the price at forecast time (Hindcast, Ye et al. 2026); dynamic, prospective question sets (ForecastBench, Karger et al. 2025) | evaluation is prospective only; evidence must be collected by the cutoff (R-PIT-5); benchmark price recorded at or before the cutoff (R-EVAL-5) |
| Aggregating evidence | extremising helps only with known signal independence (Satopää et al. 2014; Baron et al. 2014) | bounded sum with a total budget B (R-EVD-4) |

Two candidates were considered and not adopted. **E-values as the primary P2 test**: they allow
unlimited looks, but at a cost in power, and the P2 question is about regime means, which the group
sequential test answers directly. **Extremising the evidence sum**: it needs the independence
structure that the evidence ledger cannot yet measure (R-EVD-6).

---

## 5. What v2 got right, and v3 keeps

- **The three-proposition frame** and the insistence that each fails independently.
- **The regime argument.** Effective sample size has a ceiling of `1/r_between` that time cannot
  lift, so `g` must be sampled rather than bootstrapped around. F1 corrects how that is done, not
  whether.
- **Point-in-time correctness**, including the observation that the timestamp *format* is part of
  correctness.
- **Commitment to content, not labels**: manifests, RFC 8785 checked against ECMAScript, RFC 3161
  receipts bound to the head and checked against OpenSSL.
- **Refusal over repair**: crossed books, stale books, rules amendments as new contracts,
  resolutions as revisions.
- **Enforce, don't assert.** v3 makes this auditable: every requirement carries an enforcement
  status.

---

## 6. Implementation status

v3 first listed each item below as `DEFECT` (the code contradicted the requirement) or `SPECIFIED`
(not yet built). Phase 2b closed the evaluation path before any look was recorded, because after
that a changed gate is a changed plan. Current status is in the protocol's §16, which
`tests/test_docs.py` checks.

| ID | was | now | what changed | shown by |
|---|---|---|---|---|
| R-EVAL-2 | DEFECT | ENFORCED | t(k − 1) on regime means; bootstrap is sensitivity only | `tests/test_stats.py`, `tests/test_evaluate.py` |
| R-EVAL-3 | DEFECT | ENFORCED | α = 0.025; exact OBF boundaries from recorded looks; information in completed regimes | `tests/test_stats.py`, `tests/test_evaluate.py` |
| R-EVAL-5 | DEFECT | ENFORCED | P2 against the price at the cutoff; separate, cutoff-checked benchmark table | `tests/test_evaluate.py`, `db/test_schema_v2.py` |
| R-MKT-1 | DEFECT | PARTIAL | penalised logistic MLE centred on the market, with standard errors; training-partition use is the caller's | `tests/test_phase2b.py` |
| R-EVD-3 | DEFECT | ENFORCED | λ applied once, inside the cap | `tests/test_phase2b.py` |
| R-PROB-3 | DEFECT | ENFORCED | versioned `horizon_width_floors`, checked by trigger | `db/test_schema_v2.py` |
| R-REF-2 | DEFECT | ENFORCED | Gamma–Poisson with exact quantiles; unit-invariant prior | `tests/test_phase2b.py` |
| R-PROB-4 | SPECIFIED | PARTIAL | closed method vocabulary by CHECK; decisions do not yet flag a no-coverage method | `db/test_schema_v2.py` |
| R-EVD-4 | SPECIFIED | ENFORCED | total budget B | `tests/test_phase2b.py` |
| R-DEC-2 | SPECIFIED | ENFORCED | void/50-50 mass u in EV, recorded in notes | `tests/test_phase2.py` |
| R-EVAL-7 | PARTIAL | ENFORCED | > 10% exclusions → not evaluable; missing benchmark counts | `tests/test_evaluate.py` |
| R-EVAL-9 | PARTIAL | ENFORCED | calibration intercept and slope with SEs; CORP | `tests/test_evaluate.py` |
| R-EVAL-10 | SPECIFIED | ENFORCED | non-binding futility; market plans must declare Δ_min | `tests/test_evaluate.py` |
| R-GOV-3 | SPECIFIED | ENFORCED | plan records protocol version | `tests/test_evaluate.py` |
| R-EVAL-14 | new | ENFORCED | anytime-valid harm monitor | `tests/test_stats.py`, `tests/test_evaluate.py` |
| R-EVAL-6/11/12/13 | SPECIFIED | SPECIFIED | decision schedule, fixed sequence, detectable effect, regime declaration | — |
| R-MKT-2, R-PIT-5 | new | SPECIFIED / PARTIAL | per-tier market fit; prospective-only evidence | — |
| R-P1-1, R-P3-1 | SPECIFIED | SPECIFIED | P1 audit protocol; P3 estimand | — |
| R-INT-4 | SPECIFIED | SPECIFIED | TSA signature and certificate validation | — |

Gate figures after the change (`phase1/gate_calibration.py`, seed 20261217): false-positive rate
at 12 regimes 2.25% ± 0.19% (was 4.53%); 52 weekly looks 2.45% / 77.9% power (was 0.68% /
56.7%); market slope on a calibrated market 1.05 ± 0.04 (was 2.80).
