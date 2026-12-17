# SPINE Protocol v3

**Status:** current, normative. **Date:** 17 Dec 2026.
**Supersedes:** SPINE v2 (`docs/history/SPINE-DESIGN-V2.md`), retained for its derivations and the
record of how each rule was found. **Review that produced this version:** `docs/PROTOCOL-REVIEW.md`
(findings F1–F17, and the literature check in its §4). **Methods are cited in §17.**

**What this document is.** The rules SPINE operates under, stated so that each one can be checked.
v2 explained why each rule exists. v3 says what each rule requires, gives it an identifier, and
records whether the code enforces it. The reasoning is kept short here. The long form is in v2 and
in the phase reports, and this document points to them.

**Posture: paper only.** Operations are UK-based, where Polymarket is close-only on both frontend
and API. Live trading is **out of scope** (§2.1).

**What has been demonstrated:** the machinery, including evaluation instruments whose error
rates were measured by simulation against known answers (§3.2, §3.6). **What has not:** any
forecast skill, any edge against the market, or any economic result. No live forecast has been
scored.

---

## 0. Conventions, and what changed from v2

### 0.1 How to read a requirement

**MUST**, **MUST NOT**, **SHOULD** and **MAY** are used as in RFC 2119. Every normative statement
carries an identifier such as **[R-EVAL-3]**. §16 lists them all, each with a status:

| status | meaning |
|---|---|
| `ENFORCED` | The schema or code refuses a violation, and a named test shows the refusal. |
| `PARTIAL` | Part of the requirement is enforced. §16 says which part is not. |
| `DEFECT` | The code currently contradicts the requirement. It is tracked, and it must be fixed before the stated milestone. |
| `SPECIFIED` | Not yet built. Nothing in the record may claim it. |
| `POLICY` | A human procedure. It is enforced by review and record-keeping, not by code. |

A requirement with any status other than `ENFORCED` is a statement of intent. **A report, a
summary or a gate readout MUST NOT describe a `DEFECT` or `SPECIFIED` requirement as holding
[R-DOC-1].**

### 0.2 Changes from v2

| area | v2 | v3 | finding |
|---|---|---|---|
| Inference at regime level | percentile bootstrap of regime means | t on k − 1 df; bootstrap kept as a sensitivity readout | F1 |
| Sequential budget | default α = 0.05 one-sided, increment-only thresholds | α = 0.025 one-sided in total, correlation-aware boundaries, information measured in regimes | F2 |
| P2 benchmark | reference-class baseline | **contemporaneous market price**; base rate is secondary | F3 |
| Market-conditioned fit | least squares on logit(0.999/0.001) | penalised maximum likelihood | F4 |
| Interval width floor | forecaster-supplied per row | registered per horizon class | F5 |
| Interval meaning | undefined | closed vocabulary with stated coverage | F6 |
| Evidence aggregation | λ applied twice; no total bound | λ once, inside the cap; total budget | F7 |
| Hazard estimator | Beta form applied to a rate | Gamma–Poisson | F8 |
| EV | YES valued at p_lo only | includes void/50-50 mass | F9 |
| P1, P3 | no gate | audit protocol; P3 estimand | F10 |
| Multiplicity, futility, eligible sample, exclusions | unstated | fixed sequence; non-binding futility; decision schedule; exclusion bound | F11–F14 |
| Benchmark price for an independent forecast | read from the forecast row | recorded separately, observed at or before the cutoff, never revised, so the forecaster stays blind to it | F3, §12.2 |
| Harm detection | none between looks | anytime-valid confidence sequence on the score difference, reported at every look, never a pass | §3.7 |
| Reliability | ten fixed bins only | bins plus CORP (isotonic) decomposition, which needs no binning choice | §3.4 |
| Hazard prior | unit-dependent | Gamma prior converted so the forecast does not change with the exposure unit | F8, §5.3 |
| Retrieval leakage | not addressed | prospective-only evidence; date-filtered search excluded from any scored forecast | §8.5 |
| Rescoring | `label_not_available` rows written, then never rescored | not written; the forecast stays pending until it can be scored | F16 |

### 0.3 Change control

The protocol is versioned. Every evaluation plan records the protocol version it was declared
under, and the plan is governed by that version to its end **[R-GOV-3]**. A change to any
`R-EVAL-*` requirement doesn't apply to a plan that has already recorded a look. Applying it
requires a new plan, with its own budget, and the old plan's looks stay on the record.

---

## 1. The organising frame: three propositions, tested separately

> **A verified fact is not necessarily predictive information.
> Predictive information is not necessarily an opportunity at the available price.**

| | claim under test | estimand | unit of inference | benchmark | gate |
|---|---|---|---|---|---|
| **P1 · Evidence** | Claims are extracted, verified and attributed without fabricating corroboration | extraction fidelity; false-corroboration rate; correction-miss rate | audited claim | fixed thresholds (§12.2) | interval bounds, R-P1-1 |
| **P2 · Prediction** | The forecasts carry information beyond the price | mean paired Brier difference against the market price at the same cutoff | regime | contemporaneous market price | sequential one-sided test, R-EVAL-5 |
| **P3 · Opportunity** | That information survives execution and costs | mean simulated net P&L per $1 of maximum loss, abstentions included | regime | zero | same test, fixed sequence after P2, R-P3-1 |

The propositions can fail independently, and **a pass on one says nothing about the others**. A
system can pass P1 and P2 and still be worthless. P3 is answered as a research question under the
paper posture: whether the edge *would have* survived simulated execution against recorded books.

---

## 2. Premise and eligibility

### 2.1 Gate zero: jurisdiction, resolved as paper only

Operations are UK-based. Polymarket is close-only there on frontend and API. Therefore:

- No account, wallet, key, order placement or KYC. The venue client **MUST NOT** contain an
  authentication path **[R-SCOPE-1]**.
- There is no order-management service. It **MUST NOT** be built under this protocol
  **[R-SCOPE-2]**.
- Live trading re-enters scope only through a change in circumstance: a licence Polymarket does
  not hold, or relocating operations. **It never re-enters by passing a gate in this document**,
  and a change of scope requires a new protocol version **[R-SCOPE-3]**.

Not legal advice. The position above is from the venue's published geoblock policy.

### 2.2 Scope, stated once

| tier | horizon | action | can validate |
|---|---|---|---|
| **T1** | 7–14 days | paper | the short-horizon model only |
| **T2** | 1–6 months | paper | the mid-horizon model only |
| **T3** | 6 months – 2 years | publish only | nothing, on any human timescale |

These are three models, not one model at three horizons. **Calibration earned at T1 transfers to T3
not at all.** Every published T3 forecast MUST carry that disclosure **[R-SCOPE-4]**.

---

## 3. What can and cannot be established

### 3.1 Power

**The unit of inference is the regime (§3.2), so power is a function of regime count.** Let `D_j`
be the mean paired score difference in regime `j`. Assume it has mean `Δ` and between-regime
standard deviation `σ_R`. A one-sided test at level α with power 1 − β needs approximately

```
k ≳ ( (t_{1−α, k−1} + t_{1−β, k−1}) · σ_R / Δ )²
```

At α = 0.025 and 80% power, **twelve regimes detect an effect only if Δ ≥ 0.89 σ_R**. That means
an effect that is large relative to how much regimes disagree. Twelve is the *validity* floor
(§3.2), not a power guarantee, and a plan SHOULD state the `Δ/σ_R` it can detect at its declared
`K_R` **[R-EVAL-12]**.

`σ_R² = τ² + σ_d²·(1 + (m − 1)ρ_w)/m`, where `τ²` is genuine between-regime variance, `σ_d²` the
per-forecast variance of the paired difference, `m` the forecasts per regime and `ρ_w` their
within-regime correlation. Adding forecasts per regime shrinks only the second term. **Only adding
regimes shrinks the first.**

The per-observation approximation from v2 remains correct as the special case `τ = 0` with
independent forecasts. Using the gate's level (one-sided 2.5%, z = 1.96) and 80% power:

```
n_eff ≳ (1.96 + 0.8416)² × 4 / BSS = 31.4 / BSS
```

It is a scenario, not a law. It substitutes benchmark variance for the model-conditional term and
drops `Var(δ²)` (v2 §3.1). The real requirement MUST be established by simulating the actual
question mix and decision rule.

### 3.2 Serial dependence: regimes, not weeks

Measured in Phase 1 (`phase1/serial_dependence.py`, `docs/PHASE1-REPORT.md`). A component `g` that
every observation shares (one analyst, one frozen model, one macro period) caps effective sample
size at `1/r_between`, however long the record runs:

| `r_between` | n_eff ceiling | weeks to n_eff = 314 |
|---|---|---|
| 0.0000 | unbounded | 53 |
| 0.0032 | 312 | **unreachable** |
| 0.0500 | 20 | **unreachable** |

A week-level bootstrap can't see `g`, so with `r_between = 0.05` it fires on noise 37–38% of the
time whether it runs 52 weeks or 260. The remedy is to **sample `g`**: rotate the shared component
and make the regime the unit of inference.

| independent regimes | false-positive rate | source |
|---|---|---|
| 1 | 43.5% | Phase 1, 200 trials |
| 4 | 13.0% | Phase 1, 200 trials |
| 12 | 4.53% ± 0.27% (percentile bootstrap) · **2.25% ± 0.19% (t, 11 df, `scoring.regime_t_test`)** | `phase1/gate_calibration.py`, 6,000 trials |

Requirements:

- Every forecast MUST carry a `regime_id`, and scoring MUST group by it **[R-EVAL-1]**.
- No look may be evaluated with fewer than **12 regimes** **[R-EVAL-1]**.
- Regime-level inference MUST use the t distribution on `k − 1` degrees of freedom, applied to
  regime means. The regime bootstrap MAY be reported as a sensitivity readout and MUST NOT decide
  a gate **[R-EVAL-2]**.

The t test is conservative at 12 regimes when per-regime outcomes are skewed (0.40% against a
nominal 2.5% in the skewed scenario of `phase1/gate_calibration.py`); the percentile bootstrap is
anti-conservative in the normal one (4.53%). With few clusters, erring conservative is the
recommended practice, and t on `G − 1` degrees of freedom is the standard small-cluster reference
distribution (MacKinnon, Nielsen & Webb 2023). A wild-cluster bootstrap MAY be added as a further
sensitivity readout. It does not replace t.

**What a regime is.** A regime is a declared, contiguous period in which the shared component is
held fixed: one model version, one analyst assignment, one calendar block of at least four weeks.
Regimes MUST be declared before they start, and what varies between them MUST be named
**[R-EVAL-13]**. Freeze *within* a regime so each forecast can be reconstructed. Rotate *across*
regimes so `g` is sampled.

`r_between` is a measured deliverable. Phase 3 estimates it from the record
(`scoring.estimate_r_between`) and reports it with every look.

### 3.3 Basket size

v2's claim that `n_eff` is non-monotonic in basket size holds only for an equally weighted
estimator. "One market per cluster" is a workload heuristic, not a statistical optimum. Clustered
observations are handled by aggregating to the regime (§3.2), not by discarding markets.

### 3.4 Skill is not calibration

A positive skill score can come entirely from resolution while reliability stays poor. Every gate
readout MUST report, separately **[R-EVAL-9]**:

- reliability and resolution at **ten fixed bins** (the Murphy decomposition, with its within-bin
  residual);
- **calibration intercept and slope**, from a logistic regression of outcome on `logit(p)`, with
  intervals. Unlike binned reliability, these are comparable across sample sizes.

- the **CORP decomposition** (Dimitriadis, Gneiting & Jordan 2021): forecasts are recalibrated by
  isotonic regression (pool-adjacent-violators), and the Brier score splits exactly as
  `S = MCB − DSC + UNC` (miscalibration, discrimination, uncertainty). It needs no bin count, and
  readouts SHOULD show its reliability diagram.

All are reported by family and by horizon tier, and for the benchmark as well as the forecast, so a
forecast's slope is read against the market's own.

**The market is not calibrated in the same way at every horizon.** Large studies of Polymarket and
Kalshi find calibration slopes near 1 for prices within hours of resolution but well above 1 at
horizons over a month, especially in politics (Le 2026: 1.31 on Polymarket political markets). The
direction of favourite–longshot effects also differs between studies and domains. So a
market-conditioned model (§5.2) MUST be fitted per horizon tier, never pooled across tiers
**[R-MKT-2]**, and the P2 readout reports the market's own slope beside the forecast's.

### 3.5 Error-rate budget

| test | level | familywise rule |
|---|---|---|
| P2 primary | one-sided α = **0.025**, total over all looks | tested first |
| P3 primary | one-sided α = 0.025 | tested only if P2 rejects (fixed sequence) |
| ablations, slices, secondary benchmarks | none | exploratory; intervals only; never a gate |
| P1 audit | estimation with 95% Wilson intervals | separate track; thresholds, not tests |

The fixed sequence holds familywise error at 2.5% across P2 and P3 without splitting α
**[R-EVAL-11]**. A secondary result MUST NOT be reported as a pass of anything.

### 3.6 Sequential monitoring

Forecasts accumulate continuously, the gate is cheap to run, and someone will look. Checking a
fixed 95% bound weekly for a year inflates the false-positive rate to **19.3%** with no bad faith
involved (`phase1/sequential_peeking.py`). Therefore:

- An evaluation plan MUST be declared before the record it covers begins. It names its slice,
  planned regimes `K_R ≥ 12`, the regime counts at which looks occur, α, the spending function, the
  protocol version, who declared it, and `Δ_min` (below). The plan is immutable and undeletable.
  Every look is recorded append-only, and looks are capped at the declared number **[R-EVAL-4]**.
- **Information fraction is `t = k / K_R`**, where `k` is the number of completed regimes, meaning
  every forecast in the regime is resolved or excluded. It is not the look index or calendar time
  **[R-EVAL-3]**.
- Efficacy boundaries come from the Lan–DeMets O'Brien–Fleming spending function at one-sided
  total α = 0.025. They MUST be computed with the correlation between looks included, either by
  recursive numerical integration or by an equivalent exact method. The per-look increment rule
  `Φ⁻¹(1 − Δα_k)` is not acceptable **[R-EVAL-3]**. With t-based statistics at small df, a look
  rejects when the one-sided t p-value on `k − 1` df is below the boundary's nominal one-sided
  p-value `1 − Φ(b_k)`.
- Each boundary is computed from the information fractions and boundaries **of the looks actually
  recorded**, so a look taken at an unplanned regime count still spends only the budget its
  fraction allows. The final look forces `t = 1` and spends what remains. A look with no new
  completed regime since the last one is refused, because it would spend budget on no information
  **[R-EVAL-3]**.
- **Futility (non-binding).** At any look, if the one-sided 90% *upper* confidence bound for `Δ`
  lies below `Δ_min`, the readout MUST say so and SHOULD recommend stopping. `Δ_min` is the
  smallest effect worth having, declared in the plan. A non-binding rule spends no α
  **[R-EVAL-10]**.

The cost of getting this wrong was measured (`phase1/gate_calibration.py`). At the effect a single
final test detects 80% of the time:

| looks | procedure | false-positive rate | power |
|---|---|---|---|
| — | single final test | 2.5% | 80% |
| 52 | increment rule, α = 0.05 (the v2 default) | 0.68% | 56.7% |
| 52 | increment rule, α = 0.025 | 0.36% | 49.8% |
| 52 | **exact OBF, α = 0.025 (`spine/sequential.py`)** | **2.45%** | **77.9%** |
| 52 | simulation-calibrated OBF (cross-check) | 2.44% | 77.8% |
| 10 | increment rule, α = 0.05 | 2.07% | 74.1% |
| 10 | **exact OBF, α = 0.025 (`spine/sequential.py`)** | **2.50%** | **78.4%** |
| 10 | simulation-calibrated OBF (cross-check) | 2.49% | 78.4% |

The increment rule is safe and wasteful. On a weekly schedule it misses a real edge more than four
times in ten. The exact boundaries agree with an independent simulation to within its Monte Carlo
error, and reproduce the published K = 3 and K = 5 O'Brien–Fleming values to four decimals
(`tests/test_stats.py`). With unequal look spacing (`t` = 0.2, 0.45, 0.7, 1.0) the simulated
false-positive rate is 2.44% over 40,000 paths.

### 3.7 Anytime-valid harm monitor

The group-sequential test answers one question at planned looks. A forecaster that is actively
*worse* than the market should not wait for the next look to be seen. Every readout MUST report an
**anytime-valid 95% confidence sequence** for the mean paired score difference, over all scored
observations in time order, and MUST flag **harm** when its upper bound is below zero
**[R-EVAL-14]**.

- The sequence is the predictable-plug-in empirical-Bernstein construction of Waudby-Smith &
  Ramdas (2024), on the differences mapped to `[0, 1]`, intersected over time. It is valid at every
  stopping time, so it may be read as often as anyone likes (`spine/anytime.py`).
- Its target is the average *conditional* score difference given the past, which needs no
  independence between forecasts: only that each forecast is fixed before its outcome (Choe &
  Ramdas 2024; Henzi & Ziegel 2022). That is why it can run per observation while the gate runs
  per regime.
- **It never passes anything.** It is a different estimand from §3.6's, it spends no part of α,
  and a lower bound above zero is reported as information, not as a gate result. It exists to stop
  a harmful forecaster early, never to start a claim.

Simulated ever-miscoverage under a constant and under a drifting mean is at most 5%
(`tests/test_stats.py`).

---

## 4. Architecture

| layer | owns | proposition |
|---|---|---|
| **Contract registry** | exact target, rules version, deadline and timezone, payout states, eligibility, resolution history | P3 boundary |
| **Evidence ledger** | artifacts, claims, lineage, contradictions, corrections, availability times | P1 |
| **Forecasting** | baseline, independent forecast, market-conditioned forecast | P2 |
| **Decision and risk** | executable price, costs, uncertainty, exposure, eligibility; usually outputs *abstain* | P3 |

One process per container, `tini` as PID 1, SQLite in WAL with `busy_timeout` on local disk.
**Start small.** Add infrastructure when its operational benefit is concrete, never as a proxy for
rigour.

---

## 5. The probability model

### 5.1 Estimate, uncertainty, permission

| quantity | meaning | constraint |
|---|---|---|
| **estimate** `p_est` | best estimate of the outcome | integer basis points in (0, 10000). **Nothing else.** [R-PROB-1] |
| **uncertainty** `[p_lo, p_hi]` | uncertainty about the estimate, by a named method | contains the estimate [R-PROB-2]; width ≥ the floor for the horizon class [R-PROB-3] |
| **permission** | whether to act, and how much | exposure caps; abstention states a reason |

**Cap exposure, not the probability of reality.** A ten-day event can legitimately be 2%.

**Width floors are a property of the horizon class, not of the forecaster.** The floor MUST be read
from a registered table keyed by the proposition's `horizon_class`, and the schema MUST check
`p_hi − p_lo ≥ floor(horizon_class)`. A value supplied by the caller doesn't satisfy this
**[R-PROB-3]**.

**The interval MUST mean something stated.** `uncertainty_method` MUST come from a closed
vocabulary. Each method registers its nominal coverage and *what* it covers **[R-PROB-4]**:

| method | covers | nominal |
|---|---|---|
| `beta_posterior_80` | the reference-class probability | 80% central credible |
| `gamma_hazard_80` | the class event rate, mapped to the deadline | 80% central credible |
| `market_residual_80` | the recalibrated market probability | 80% predictive, from fitted residuals |
| `shifted_plus_model_risk` | nothing; a declared heuristic | none claimed |

The floors are registered in `horizon_width_floors`, versioned and immutable, and are currently
provisional: **T1 200 bp, T2 400 bp, T3 800 bp**. A model whose interval comes out narrower than
the floor (log-odds intervals collapse near 0 and 1) MAY widen it to the floor
(`models.widen_to_floor`). Widening only raises coverage, so the stated nominal level stays true;
the estimate does not move, and the widening is recorded in the forecast's components.

A decision whose conservative EV rests on a method with no nominal coverage MUST record that
**[R-PROB-4]**. Interval coverage is checked against the coverage of what the method says it covers
(the class rate or the recalibrated probability). It is never checked against single binary
outcomes.

A SQL `CHECK` **rejects a row**. Nothing in this protocol clamps a stored value.

### 5.2 Two forecasts, not one

- **Independent forecast.** Produced without seeing the target price. It measures what the evidence
  system knows on its own.
- **Market-conditioned forecast.** It tests whether evidence adds anything beyond the
  contemporaneous price:

```
logit(p_{m,t}) = a_g + b_g · logit(q_{m,t}) + f_g(x_t, h)
```

**[R-MKT-1]** It MUST be fitted by **penalised maximum likelihood** (logistic), maximising

```
ℓ(a, b, θ) − (κ/2)·[ a² + (b − 1)² + ‖θ‖² ]
```

The penalty is centred on the market (a = 0, b = 1, θ = 0) so that with no data the model returns
the price unchanged. κ is a registered parameter (provisionally 10). Fitting MUST use the training
partition only (§8.3), and the fit MUST report (a, b) with standard errors. Least squares against
stand-in values for the outcomes is not an estimator of this model: on a perfectly calibrated
market it returns b ≈ 2.8 (F4).

Measured on simulated markets with known slope (`phase1/gate_calibration.py`, n = 5,000):

| true b | v2 least squares | penalised MLE (se) |
|---|---|---|
| 0.7 | 1.98 | 0.65 |
| 1.0 | 2.80 | 1.05 (0.04) |
| 1.4 | 3.30 | 1.41 |

A separable sample, where a finite maximum does not exist, is refused rather than reported with
exploding coefficients. The 80% interval of a market-conditioned forecast is the
`market_residual_80` method (§5.1).

### 5.3 Reference classes

`p₀ = (k + α)/(n + α + β)`, with α and β fitted **per family** from that family's history. Beta(1,3)
has prior mean 0.25 and is not a rare-event default.

Classes are **immutable versions** **[R-REF-1]**:

- frozen before any member's event;
- `k` and `n` derived from the roster, never supplied;
- the exposure unit named;
- the selection rule committed by content hash, not by name.

"Will X happen by date D" is a **hazard problem** **[R-REF-2]**. The rate MUST be estimated as
Gamma–Poisson, with a prior Gamma(a, b) where `a` is in events and `b` in the class's named
exposure unit:

```
λ̂ = (k + a) / (E + b)        P(by D | not yet at t) = 1 − exp(−λ̂ · (D − t))
```

Its interval MUST come from Gamma(k + a, E + b) quantiles, mapped through the same monotone
transform. A Beta prior fitted as a probability MUST NOT be reused as a rate prior, because its
weight would then change with the choice of unit. `exposure_units` and its unit name are stored so
the forecast can be rebuilt from the record **[R-REF-1]**.

When the prior is not supplied in event and exposure terms, it is converted from the family's
fitted Beta(α, β) as `a = α`, `b = (α + β) · E / n`. That gives the prior the same prior mean rate
and the same weight in events whatever the exposure unit is. The test is that a class measured in
days and the same class measured in weeks give the same forecast to the basis point
(`tests/test_phase2b.py`).

### 5.4 Conditional probability

```
P(B) = P(B|A)·P(A) + P(B|¬A)·P(¬A)
```

`P(B|¬A)` MUST be supplied explicitly. There is no default, and "B cannot occur without A" is a
separate, named claim (`exclusive()`) **[R-PROB-5]**.

### 5.5 The coordination penalty is a subjective prior

`p ← p·ρ^(N−1)` is a made-up form with a made-up constant. It MAY be used only as a labelled
subjective assumption reported as a band over ρ ∈ [0.5, 0.9]. The function MUST NOT return a bare
point estimate **[R-PROB-6]**. At ten actors the band spans a 198× range. `decision_sensitive()`
answers the only question that matters: does the guess decide the outcome?

---

## 6. Evidence → contract effects

A likelihood ratio means nothing without a target:

```
LLR_{c,m,t} = log [ P(E_c | Y_m = 1, I_{t⁻}) / P(E_c | Y_m = 0, I_{t⁻}) ]
```

Claims and effects are separate objects. An effect is keyed by **(claim, contract, horizon,
estimator, model version, vintage)**, and retrieval is horizon-scoped **[R-EVD-1]**.

**Aggregation, exactly [R-EVD-2, R-EVD-3, R-EVD-4]:**

```
w_c   = min(1, √(n_eff,c / N_ref))
φ_c   = clip( λ · w_c · LLR_c ,  −cap_c, +cap_c )        one φ per (event cluster, contract, horizon)
logit(p) = logit(p₀) + clip( Σ_c φ_c ,  −B, +B )
```

- `cap_c` is derived from the claim's own verification state and cannot be supplied by the caller
  **[R-EVD-2]**.
- **λ appears exactly once, inside the clip.** Scaling the capped sum again lets λ > 1 breach every
  cap, which is v1's failure **[R-EVD-3]**.
- `B` is a registered total evidence budget per forecast, provisionally 2.0 in log-odds (a move
  from 50% to at most 88%). Without it, twenty capped claims move a forecast twenty caps. The
  unclipped sum and whether the budget bound are recorded in the forecast's components
  **[R-EVD-4]**.
- These rules follow the forecast-aggregation literature: extremising a combination of
  partially-dependent signals helps only when their independence is known (Satopää et al. 2014;
  Baron et al. 2014). Absent that knowledge, a bounded sum is the conservative choice.
- Summing log-likelihood ratios assumes the clusters are conditionally independent given the
  outcome. That is why aggregation happens per *event cluster*, not per article.

Prefer fitted event-family models to hand-assigned ratios. **An LLM-generated "likelihood ratio of
3.2" is not a measurement.** It is typed `llm_proposed_unvalidated` and is excluded from forecasts
unless requested explicitly **[R-EVD-5]**.

An unmeasured source pair is assumed correlated at a declared floor, never independent, and
`n_eff` is clamped at the headcount **[R-EVD-6]**.

---

## 7. Verification

### 7.1 Four questions, answered separately

Each claim records **[R-VER-1]**:

1. **authenticity**: is this really the filing, statement or dataset?
2. **faithful extraction**: are negation, qualification, scope and date preserved?
3. **what it establishes**: the underlying fact, or only that someone asserted it?
4. **contract relevance**: does the fact bear on the *resolution condition*?

Treatment depends on the claim and the contract, never on a blanket label for the source.

### 7.2 Lineage, not source counting

Build the provenance graph: artifact → claim → cited upstream evidence → reporting origin →
contract. Co-publication measures coverage overlap, not error independence.

**Textual overlap groups duplicates, never events.** Two independent reports of one committee vote
had Jaccard similarity 0.061 (`docs/EVIDENCE-REPORT.md` §3). So collection is **query-driven from
the registry**. Queries are predeclared and stamped, the query that retrieved each item is stored,
and a failed fetch is recorded as a run **[R-VER-4]**.

### 7.3 Contradictions and corrections

Contradictions are recorded, never auto-applied, and are adjudicated with the decision logged
**[R-VER-2]**. Resolutions are **revisions**: append-only, undeletable, each correction carrying a
reason and a named adjudicator. Scores are keyed by the revision they were computed against
**[R-VER-3]**.

---

## 8. Point-in-time correctness

### 8.1 Five times, one retrieval key

**event_at · claimed_published_at · first_seen_at · artifact_created_at ·
available_for_decision_at.** Only the last governs retrieval, for derived features too
**[R-PIT-1]**.

Every compared timestamp MUST be in the canonical form `YYYY-MM-DDTHH:MM:SS.sssZ`, checked by the
schema. Retrieval is a string comparison, and `'.'` sorts before `'Z'` **[R-PIT-2]**. Timestamps
that are only recorded (a source's own claim) stay as the source wrote them. Hash-committed
timestamps are validated, never reshaped.

### 8.2 Corrections do not leak backwards

A value observed at 10:00 and corrected at 11:00: a forecast reconstructed for 10:30 receives the
original value **[R-PIT-3]**. Any feature store adopted later MUST pass the same test on its own
backend. Feast does not do this by default.

### 8.3 Split by label availability

Train, purged and test sets, with an embargo after the cutoff. A split that keeps less than the
declared minimum raises. Every fitted quantity is fitted inside the same discipline, fold by fold
**[R-PIT-4]**.

### 8.4 Researcher degrees of freedom

Every tunable is registered with its provenance (`measured` / `derived` / `declared` /
`external`). A `declared` entry names what would replace it **[R-GOV-2]**. A forecast's inputs
manifest MUST commit to the parameter snapshot in force **[R-GOV-1]**.

### 8.5 Retrieval leakage: why evaluation is prospective only

Recent work on evaluating forecasters is unanimous on one point: a search engine's date filter
does not make a backtest point-in-time. Pages are edited after publication, and ranking itself
reflects later events. Retrieval restricted by date has been shown to lift a forecaster's Brier
score from 0.242 with leak-free documents to 0.108 with leaky ones (El Lahib et al. 2026), and
date leakage is the first of the pitfalls catalogued for LLM forecasters by Paleka et al. (2025).
Replay benchmarks such as Hindcast (Ye et al. 2026) handle it by scoring only against frozen
archives and the market price at the forecast time. Therefore:

- **Evidence used in a scored forecast MUST have been collected by SPINE's own collector at or
  before the forecast's cutoff**, with `first_seen_at` and `available_for_decision_at` recorded at
  collection time (§8.1). Material retrieved later with a date filter MUST NOT enter a scored
  forecast, and a reconstructed forecast MAY only read evidence that was available at its cutoff
  **[R-PIT-5]**.
- Backtests on historical markets MAY be run for development. They are never evidence for P1–P3
  and MUST be labelled as possibly leaky wherever they are reported **[R-PIT-5]**.
- The P2 benchmark price is the market price observed **at or before** the cutoff, recorded once
  and never revised (§12.2).

---

## 9. Data model

`db/schema_v2.sql` (STRICT tables, append-only triggers, recursive-CTE cycle check), with the probe
suite in `db/test_schema_v2.py`. Counts belong to the tests, not to this document.

### 9.1 Pre-registration needs an external anchor

The hash chain detects tampering *within* a chain **[R-INT-1]**. It cannot show when the chain was
made. The head MUST be anchored externally:

- An RFC 3161 receipt MUST be parsed (strict DER) and its messageImprint MUST equal the head it
  claims to anchor. `anchored_at` MUST agree with the receipt's genTime, and coverage is counted
  only from checked anchors **[R-INT-3]**.
- The TSA's **signature and certificate chain** MUST be verified against a declared, pinned root
  before any anchor is described as establishing *who* timestamped it **[R-INT-4]**.

### 9.2 Commit to inputs, not their names

Every forecast references a content-addressed manifest: data snapshot, evidence, model
configuration, parameter snapshot, market rules and, for LLM-assisted work, the actual prompts and
outputs. Every stored manifest MUST hash to its key **[R-INT-5]**.

The canonical form is **RFC 8785** **[R-INT-2]**: numbers formatted as ES6 `Number::toString`,
keys sorted by UTF-16 code unit, unpaired surrogates refused, and nesting bounded at 64 levels. It
is checked against ECMAScript (`tests/interop_jcs.py`): 50,000 doubles and 6,000 payloads, zero
disagreements.

### 9.3 A freeze timestamp proves almost nothing

`frozen_at < created_at` is necessary and far from sufficient. Selection rules are predeclared per
family and committed by hash. Defining a class and applying it are separate, logged acts
**[R-POL-1]**.

---

## 10. Decision and execution

### 10.1 Forecast the contract

Bind to the exact outcome token, rules version, deadline and timezone, and resolution source.
**The rules-text hash is part of the contract's identity**, so an amendment creates a new contract
**[R-CON-1]**. A market with no deadline or no rules text is refused, with the reason recorded
**[R-CON-2]**. Eligibility is stamped with the time it was checked.

### 10.2 Evaluate the price you could actually get

For a YES share, with `u` the probability of a void or 50/50 resolution:

```
V_YES(p) = (1 − u)·p + u/2          V_NO(p) = (1 − u)·(1 − p) + u/2
EV       = V(p_cons) − acquisition_price(size) − costs
```

- `p_cons` is the end of the interval that argues against the trade: `p_lo` for YES, `p_hi` for NO
  **[R-DEC-1]**.
- `u` is estimated per family from settlement history, with a registered prior (provisionally
  0.02). Until a family has history, `u` is that prior and the decision records `u` and its source
  in its notes **[R-DEC-2]**.
- The acquisition price is the book walked at the intended size. The spread is not subtracted
  twice **[R-DEC-3]**.
- Fees are retrieved per market.
- Days to settlement are recorded with every decision, so EV per unit of capital-time can be
  reported. It is never used as a threshold.

> Central 64%. Conservative 60%. Executable 61¢. Costs 1¢. **EV −2¢ → abstain.**

Passive fills require traded volume from a trade feed, never inferred from changes in depth. Queue
position is FIFO, and adverse selection is measured by markout **[R-DEC-7]**.

**Paper and live are different kinds of record.** `mode` is `NOT NULL` with no default, and the
eligibility invariant binds live permissions only **[R-DEC-4]**.

### 10.3 Shadow execution from day one

Book collection and shadow fills run alongside forecasting from the start. Books carry the
availability-time discipline. A **crossed book is refused** **[R-DEC-6]**, and a **stale book is
refused** past its maximum age **[R-DEC-5]**.

---

## 11. Risk and safety

### 11.1 Health leases and halt

Permission to record a *permitted* decision is gated by an **expiring health lease**, never by a
persistent flag. A lease states its basis, cannot be extended, cannot be dated ahead of the clock,
and is never deleted. **Halt ends every live lease for the scope**, and `permitted()` distinguishes
never granted, lapsed and halted **[R-RISK-1]**.

Under the paper posture, halt means: **no new permitted decisions, monitoring and audit writes
continue, and paper decisions record that a live run would have abstained.** The semantics for
resting orders, cancellation and reconciliation in v2 §11.1 apply only if R-SCOPE-3 is ever met,
and they would then need to be specified again.

### 11.2 Sizing

Limits derive from the **loss budget, exit-side liquidity, uncertainty (reduction only) and
concentration on the `loss` dependence graph**. The binding constraint is reported. `n_eff` MUST
NOT appear in sizing **[R-RISK-2]**.

### 11.3 Untrusted input

Retrieved text is untrusted throughout. It can never instruct tools, expose secrets or alter
controls, and **the risk checks sit outside any LLM's authority** **[R-UNT-1]**:

- Bidirectional overrides in source text are kept verbatim and flagged. In our own assertions they
  are refused.
- Unsafe link schemes are dropped at ingest, and the drop is recorded.
- SQL is parameterised by construction, checked by an AST test.

---

## 12. Evaluation programme

### 12.1 Eligible sample and decision schedule

- Each family's **selection rule** is frozen and committed by hash before any decision in its plan
  **[R-POL-1]**.
- Each eligible contract is decided on a **fixed schedule** declared in the plan (for example,
  weekly at a fixed UTC time while the contract is open and at least `h_min` from its deadline).
  Every scheduled decision is recorded, abstentions included. **A scheduled forecast that is missing
  is scored as the benchmark**, so leaving a forecast out can't help the score **[R-EVAL-6]**.
- Comparisons are on the **same contracts at the same information cutoffs** **[R-EVAL-6]**.
- **Exclusions** are enumerated: void, disputed-unresolved, and materially amended rules. The rate
  is reported with every look. **A slice whose exclusion rate exceeds 10% is reported as not
  evaluable** rather than gated, because exclusion at that scale is selection **[R-EVAL-7]**.
- A score left stale by a resolution revision blocks evaluation until it is rescored
  **[R-EVAL-8]**.

### 12.2 The three tracks

**P1: evidence quality [R-P1-1].** Each audit wave draws a stratified random sample of **at least
200 claims** (strata: source kind × what the claim establishes). Two annotators audit each claim
independently, blind to model output. Reported with 95% Wilson intervals:

- **extraction fidelity**: faithful / audited;
- **false-corroboration rate**: among clusters counted with `n_eff > 1`, the fraction whose sources
  share an upstream origin on audit;
- **correction-miss rate**: corrections published but not linked.

The wave passes if the fidelity lower bound is ≥ 0.90 and the false-corroboration upper bound is
≤ 0.10. Both thresholds are declared parameters. **If inter-annotator agreement (Cohen's κ) is
below 0.6, the wave is not evaluable.**

**P2: forecast quality [R-EVAL-5].** The primary estimand is

```
Δ_mkt = mean over regimes of  mean_j [ Brier(q) − Brier(p) ]
```

where `q` is the contemporaneous market price at the forecast's cutoff. A benchmark price is
therefore REQUIRED for every forecast in a P2 plan, and one that is missing counts as an exclusion
(§12.1). An independent forecast is produced *without* the price, so its benchmark is recorded
separately (`forecast_benchmarks`): observed at or before the forecast's creation, recorded once,
never revised **[R-EVAL-5]**. A market-conditioned forecast already carries the price it was
conditioned on and cannot have a second one. Scoring each forecast against the price at its own
cutoff is also what replay benchmarks for prediction-market forecasters do (Ye et al. 2026).

A P2 plan MUST declare `Δ_min`; without it there is no futility rule **[R-EVAL-10]**. The test is
§3.6 on t(k − 1). Reported alongside, never gated: skill against the reference-class baseline, the
calibration terms (§3.4) for forecast and market, the harm monitor (§3.7), `r_between`, and the
bootstrap sensitivity interval.

**P3: economic quality [R-P3-1].** The primary estimand is the mean over regimes of simulated net
P&L per $1 of maximum loss, across *all* scheduled decisions, with abstentions counted as zero.
Fills are simulated against recorded books (§10.2–§10.3). It is tested only after P2 rejects (§3.5).
Reported alongside: a capacity curve (EV against intended size), markout-measured adverse
selection, drawdown and settlement delay.

**Ablations** (does dedup help? lineage weighting? verified signals? does the evidence model beat
the price?) are **exploratory, reported with intervals, and never gate** **[R-EVAL-11]**. They
exist so the pipeline can't be built without learning which parts contribute.

External benchmarks provide context, never a passmark.

---

## 13. Roadmap

Timelines depend on `r_between` (§3.2) and on how many regimes the plan declares (§3.1).

| phase | work | gate | state |
|---|---|---|---|
| **0 · Feasibility** | Jurisdiction; market screen; vintage audit; throughput pilot | eligibility known; enough independent clusters; throughput consistent with §3.1 | jurisdiction resolved; screen blocked on network access |
| **1 · Ledger and registry** | Registry, evidence ledger, availability time, anchoring | `tests/test_phase1.py`, `db/test_schema_v2.py` | **passed** |
| **2 · Narrow forecasting** | One or two families; baseline, independent and market-conditioned forecasts; shadow execution in parallel | pipeline joined end to end on fixtures | **passed on fixtures** |
| **2b · Instrument correction** | The DEFECT items in v3's first register: R-EVAL-2, R-EVAL-3, R-EVAL-5, R-MKT-1, R-EVD-3, R-PROB-3, R-REF-2; with R-PROB-4, R-EVD-4, R-DEC-2, R-EVAL-7, R-EVAL-9, R-EVAL-10, R-EVAL-14, R-GOV-3 | each moves to `ENFORCED` with a test, and `phase1/gate_calibration.py` shows nominal error rates | **passed, 17 Dec 2026**: no DEFECT remains in §16; measured rates in §3.2, §3.6, §5.2 |
| **3 · Prospective evaluation** | Forecasts under a declared plan across ≥ 12 regimes | §3.6 on P2, then P3 | blocked on live data, the human decisions below, and calendar time |
| **4 · Container** | Multi-stage build, tini, health lease, restart safety | `tests/test_serve.py` | **built** |
| **5 · Readout (terminal)** | P1 waves, P2 and P3 verdicts, `r_between`, capacity | the plan's final look, or futility | — |

**Phase 0 can end the project, and so can shadow execution or futility.** Under the paper posture,
Phase 5 ends the programme with a finding, not a position.

### What the work is waiting on

1. Running `python3 run_cycle.py --check` from a networked host.
2. **The regime rotation** (§3.2): what varies, and when each regime starts.
3. **The evaluation plan** (§3.6): `K_R`, the regime counts at which looks occur, `Δ_min`.
4. **One or two event families**, with frozen selection rules and a decision schedule (§12.1).
5. **Confirming or replacing the provisional values**: width floors per horizon class (§5.1), the
   evidence budget `B` (§6), the void prior `u` (§10.2) and the market-fit penalty κ (§5.2).

Items 2–5 are human decisions. The code refuses to proceed without them, deliberately.

---

## 13b. Data sources and access

**Free and open-source only.** Full table, with verified access terms, in `docs/DATA-SOURCES.md`.
The Gamma API and the CLOB *read* endpoints are public, so the screen, the registry and the book
snapshots need only network access. FRED/ALFRED, CourtListener and congress.gov need free keys
later. None blocks Phase 0. Stage 2 pressure vectors feed only T3, which can't be validated on a
human timescale, so FRED is low priority.

Secrets, when any are needed, are read-only file mounts under `/run/secrets/`, read once at
startup, and never exported to the environment or pasted into a conversation **[R-SEC-1]**.

---

## 13c. What this project is taking on faith

Every tunable is in `spine/params.py`, and `tests/test_params.py` refuses an unregistered constant.
`params.unsupported()` lists the `declared` ones: the project's own list of what it currently takes
on faith. Of 45 registered parameters, 35 are `declared`, 6 `derived`, 3 `external` and exactly
one is `measured`. That is the honest state of a project with no record yet, and the list is meant
to shrink as the record accumulates. v3 added declared parameters of its own: `B`, κ, the `u`
prior, the total α, the harm-monitor level, the futility level and the exclusion bound. The width
floors are declared in the schema's `horizon_width_floors` table, and `Δ_min` in each plan.

---

## 14. Unverified facts

Confirmed 19 Sep 2026. **Re-verify before 19 Mar 2027 or before relying on any of them.**

| item | status |
|---|---|
| UK close-only on frontend **and** API | confirmed via the venue's geoblock docs |
| CLOB V2 live since 28 Apr 2026; V1 clients unsupported | confirmed; do not use `py_clob_client` (V1) |
| Feast's default point-in-time join can return later backfills | confirmed via Feast docs |
| fees differ by market category | reported; verify per market |
| image digests; ALFRED/IMF/EIA vintage coverage; UMA dispute mechanics | **unverified** |

---

## 15. What could end this

1. **Serial dependence.** `r_between` above about 0.0032 makes an n_eff-based target unreachable at
   any duration. The regime design (§3.2) is the response, but if regimes disagree a lot relative
   to the effect, twelve won't be enough (§3.1).
2. **Priced-in evidence.** The most likely *scientific* failure. The P2 primary estimand (§12.2)
   now tests this directly.
3. **Execution.** Shadow fills may show the edge doesn't survive the spread.
4. **Cluster saturation.** If correlated questions dominate the universe, regimes fill slowly.
5. **Stage 3 cost.** If incentive analysis costs a day per forecast, the timeline doubles or worse.
6. **Instrument error.** A gate that fires on noise, or misses a real edge, gives a confident wrong
   answer. Four such defects were found in review (F1–F4) and closed in Phase 2b, with the error
   rates measured. A new instrument added later has to show the same measurement before it decides
   anything.

Nothing in this document establishes an accuracy or profitability advantage. The next honest
milestone is a narrow prospective experiment with frozen rules, a declared plan, explicit
abstention, and shadow execution from the first day.

---

## 16. Requirements register

Paths name the enforcing code and the test that shows the refusal. `tests/test_docs.py` checks that
every path in this table exists, that every status is from §0.1, that every `ENFORCED` row names a
test, that no identifier is listed twice, and that every identifier used anywhere in this document
or in `docs/PROTOCOL-REVIEW.md` is listed here.

| ID | requirement | status | enforced by · shown by | note |
|---|---|---|---|---|
| R-DOC-1 | Reports never describe a DEFECT or SPECIFIED requirement as holding | POLICY | `tests/test_docs.py` | partly checkable |
| R-SCOPE-1 | No authentication path in the venue client | ENFORCED | `spine/venue.py` · `tests/test_docs.py` | |
| R-SCOPE-2 | No order-management service | ENFORCED | `tests/test_docs.py` | |
| R-SCOPE-3 | Live trading re-enters only by change of circumstance and a new protocol version | POLICY | — | |
| R-SCOPE-4 | T3 forecasts disclose that calibration does not transfer | SPECIFIED | — | no T3 publishing path yet |
| R-GOV-1 | Forecast manifest commits to the parameter snapshot | ENFORCED | `spine/ledger.py` · `tests/test_phase1.py` | |
| R-GOV-2 | Every tunable registered with provenance; declared entries name a replacement | ENFORCED | `spine/params.py` · `tests/test_params.py` | |
| R-GOV-3 | A plan is governed by the protocol version it was declared under | ENFORCED | `spine/evaluate.py` · `tests/test_evaluate.py` | version recorded on the plan, NOT NULL |
| R-POL-1 | Selection rules predeclared per family, committed by hash; define and apply are separate acts | PARTIAL | `spine/refclass.py` · `tests/test_refclass.py` | hash commitment enforced; separation of acts is procedural |
| R-PROB-1 | Estimate is integer bp in (0, 10000) | ENFORCED | `db/schema_v2.sql` · `db/test_schema_v2.py` | |
| R-PROB-2 | Interval contains the estimate | ENFORCED | `db/schema_v2.sql` · `db/test_schema_v2.py` | |
| R-PROB-3 | Width ≥ registered floor for the horizon class | ENFORCED | `db/schema_v2.sql` · `db/test_schema_v2.py` | floor read from `horizon_width_floors` by trigger |
| R-PROB-4 | Closed vocabulary of uncertainty methods with stated coverage | PARTIAL | `db/schema_v2.sql` · `db/test_schema_v2.py` | vocabulary enforced; a decision does not yet record a no-coverage method |
| R-PROB-5 | `P(B|¬A)` required; exclusivity is a named claim | ENFORCED | `spine/conditional.py` · `tests/test_conditional.py` | |
| R-PROB-6 | Coordination penalty yields a band, never a point | ENFORCED | `spine/conditional.py` · `tests/test_conditional.py` | |
| R-REF-1 | Classes immutable, frozen first, counts derived, unit named, exposure stored | ENFORCED | `spine/refclass.py` · `tests/test_refclass.py` | |
| R-REF-2 | Gamma–Poisson hazard with exact interval | ENFORCED | `spine/models.py` · `tests/test_phase2b.py` | unit-invariant prior conversion tested |
| R-MKT-1 | Market-conditioned model by penalised MLE centred on the market, training partition only | PARTIAL | `spine/models.py` · `tests/test_phase2b.py` | estimator, penalty and SEs enforced; training-partition use is the caller's (R-PIT-4) |
| R-EVD-1 | Effects keyed per claim, contract, horizon, estimator, model, vintage | ENFORCED | `db/schema_v2.sql` · `tests/test_evidence.py` | |
| R-EVD-2 | Per-claim cap derived from verification state, binding the whole product | ENFORCED | `spine/evidence.py` · `tests/test_evidence.py` | |
| R-EVD-3 | λ applied exactly once, inside the cap | ENFORCED | `spine/models.py` · `tests/test_phase2b.py` | |
| R-EVD-4 | Total evidence budget B per forecast | ENFORCED | `spine/models.py` · `tests/test_phase2b.py` | |
| R-EVD-5 | LLM-proposed ratios typed unvalidated, excluded by default | ENFORCED | `spine/evidence.py` · `tests/test_evidence.py` | |
| R-EVD-6 | Unmeasured pairs assumed correlated; n_eff ≤ headcount | ENFORCED | `spine/evidence.py` · `tests/test_evidence.py` | |
| R-VER-1 | Four verification questions recorded separately | ENFORCED | `db/schema_v2.sql` · `tests/test_evidence.py` | |
| R-VER-2 | Contradictions recorded, adjudicated, never auto-applied | ENFORCED | `spine/evidence.py` · `tests/test_evidence.py` | |
| R-VER-3 | Resolutions are append-only revisions; scores keyed by revision | ENFORCED | `spine/evaluate.py` · `tests/test_evaluate.py` | |
| R-VER-4 | Collection query-driven, predeclared, provenance stored, failures recorded | ENFORCED | `spine/collect.py` · `tests/test_collect.py` | |
| R-PIT-1 | Retrieval keyed on `available_for_decision_at` | ENFORCED | `spine/ledger.py` · `tests/test_phase1.py` | |
| R-PIT-2 | Canonical timestamp form on every compared column | ENFORCED | `spine/timeutil.py` · `tests/test_timeutil.py` | |
| R-PIT-3 | A later correction is invisible to an earlier reconstruction | ENFORCED | `spine/ledger.py` · `tests/test_phase1.py` | |
| R-PIT-4 | Train/purged/test with embargo; retention floor; per-fold fitting | ENFORCED | `spine/splits.py` · `tests/test_splits.py` | |
| R-INT-1 | Forecasts immutable and hash-chained | ENFORCED | `spine/chain.py` · `tests/test_phase1.py` | |
| R-INT-2 | RFC 8785 canonical form, checked against ECMAScript | ENFORCED | `spine/canonical.py` · `tests/interop_jcs.py` | |
| R-INT-3 | RFC 3161 receipt bound to the head; coverage only from checked anchors | ENFORCED | `spine/tsa.py` · `tests/test_tsa.py` | |
| R-INT-4 | TSA signature and certificate chain verified to a pinned root | SPECIFIED | `spine/tsa.py` | `signature_checked` is always False |
| R-INT-5 | Every manifest hashes to its key | ENFORCED | `spine/ledger.py` · `tests/test_phase1.py` | |
| R-CON-1 | Rules-text hash is part of contract identity | ENFORCED | `spine/registry.py` · `tests/test_e2e.py` | |
| R-CON-2 | No deadline or rules text → refused with reason | ENFORCED | `spine/registry.py` · `tests/test_refusals.py` | |
| R-DEC-1 | EV at the conservative end of the interval | ENFORCED | `spine/decision.py` · `tests/test_phase2.py` | |
| R-DEC-2 | EV includes void/50-50 mass u | ENFORCED | `spine/decision.py` · `tests/test_phase2.py` | u recorded in the decision notes |
| R-DEC-3 | Acquisition price from the book walk at size; no double spread | ENFORCED | `spine/decision.py` · `tests/test_phase2.py` | |
| R-DEC-4 | `mode` NOT NULL, no default; eligibility binds live only | ENFORCED | `db/schema_v2.sql` · `db/test_schema_v2.py` | |
| R-DEC-5 | Stale book refused | ENFORCED | `spine/shadow.py` · `tests/test_shadow.py` | |
| R-DEC-6 | Crossed book refused | ENFORCED | `spine/shadow.py` · `tests/test_shadow.py` | |
| R-DEC-7 | Passive fills need trade-feed volume; FIFO queue; markout measured | ENFORCED | `spine/shadow.py` · `tests/test_shadow.py` | |
| R-RISK-1 | Expiring, unextendable, non-future leases; halt ends all | ENFORCED | `spine/lease.py` · `tests/test_lease.py` | |
| R-RISK-2 | Sizing from loss, exit liquidity, uncertainty (reduction), loss-graph concentration; never n_eff | ENFORCED | `spine/sizing.py` · `tests/test_sizing.py` | |
| R-UNT-1 | Bidi flagged or refused; unsafe links dropped; SQL parameterised | ENFORCED | `spine/untrusted.py` · `tests/test_untrusted.py` | |
| R-SEC-1 | Secrets as read-only mounts, never in environment or chat | POLICY | — | no secret is currently needed |
| R-EVAL-1 | `regime_id` mandatory; scoring by regime; ≥ 12 regimes per look | ENFORCED | `spine/scoring.py` · `tests/test_phase2.py` | |
| R-EVAL-2 | t on k − 1 df over regime means; bootstrap as sensitivity only | ENFORCED | `spine/scoring.py` · `tests/test_stats.py` | |
| R-EVAL-3 | One-sided α = 0.025; correlation-aware OBF; information in regimes | ENFORCED | `spine/sequential.py` · `tests/test_stats.py` · `tests/test_evaluate.py` | |
| R-EVAL-4 | Plan declared first, immutable; looks append-only and capped | ENFORCED | `spine/evaluate.py` · `tests/test_evaluate.py` | |
| R-EVAL-5 | P2 primary estimand against the contemporaneous market price | ENFORCED | `spine/evaluate.py` · `tests/test_evaluate.py` | benchmark at or before cutoff, by trigger |
| R-EVAL-6 | Fixed decision schedule; missing forecasts scored as the benchmark | SPECIFIED | — | F13 |
| R-EVAL-7 | Exclusions enumerated and reported; > 10% → not evaluable | ENFORCED | `spine/evaluate.py` · `tests/test_evaluate.py` | missing benchmark counts as an exclusion |
| R-EVAL-8 | Stale scores block evaluation | ENFORCED | `spine/evaluate.py` · `tests/test_evaluate.py` | |
| R-EVAL-9 | Reliability at ten bins plus calibration intercept and slope, and CORP | ENFORCED | `spine/scoring.py` · `tests/test_evaluate.py` | by tier through slice filters |
| R-EVAL-10 | Non-binding futility against Δ_min; P2 plans must declare Δ_min | ENFORCED | `spine/evaluate.py` · `tests/test_evaluate.py` | |
| R-EVAL-11 | P2 then P3 fixed sequence; ablations never gate | SPECIFIED | — | F11 |
| R-EVAL-12 | Plan states the Δ/σ_R it can detect at K_R | SPECIFIED | — | |
| R-EVAL-13 | Regimes declared before they start, with what varies named | SPECIFIED | — | |
| R-EVAL-14 | Anytime-valid harm monitor reported at every look; never a pass | ENFORCED | `spine/anytime.py` · `tests/test_stats.py` · `tests/test_evaluate.py` | |
| R-MKT-2 | Market recalibration fitted per horizon tier, never pooled | SPECIFIED | `spine/models.py` | the fit takes one tier's rows; nothing checks they are one tier |
| R-PIT-5 | Scored forecasts use only evidence SPINE collected by the cutoff; backtests labelled leaky | PARTIAL | `spine/ledger.py` · `tests/test_phase1.py` | retrieval by availability enforced (R-PIT-1); backtest labelling is procedural |
| R-P1-1 | P1 audit: ≥ 200 stratified claims, double-blind, Wilson bounds, κ ≥ 0.6 | SPECIFIED | — | F10 |
| R-P3-1 | P3 estimand: net P&L per $1 max loss over all scheduled decisions, by regime | SPECIFIED | — | F10 |

---

## 17. References

Methods this protocol relies on, and the evidence behind its rules. Checked 17 Dec 2026.

**Sequential and anytime-valid inference**

- Armitage, P., McPherson, C. K. & Rowe, B. C. (1969). Repeated significance tests on accumulating
  data. *JRSS A* 132(2), 235–244. Recursive integration for group-sequential boundaries.
- Lan, K. K. G. & DeMets, D. L. (1983). Discrete sequential boundaries for clinical trials.
  *Biometrika* 70(3), 659–663. Alpha spending over information time.
- Jennison, C. & Turnbull, B. W. (2000). *Group Sequential Methods with Applications to Clinical
  Trials.* Chapman & Hall/CRC. Ch. 19: numerical computation.
- Waudby-Smith, I. & Ramdas, A. (2024). Estimating means of bounded random variables by betting.
  *JRSS B* 86(1), 1–27. arXiv:2010.09686. The PrPl-EB confidence sequence in §3.7.
- Choe, Y. J. & Ramdas, A. (2024). Comparing sequential forecasters. *Operations Research* 72(4).
  arXiv:2110.00115. Anytime-valid comparison of forecasters without independence assumptions.
- Henzi, A. & Ziegel, J. F. (2022). Valid sequential inference on probability forecast
  performance. *Biometrika* 109(3). arXiv:2103.08402.

**Few-cluster inference**

- MacKinnon, J. G., Nielsen, M. Ø. & Webb, M. D. (2023). Cluster-robust inference: a guide to
  empirical practice. *Journal of Econometrics* 232(2), 272–299.

**Calibration and scoring**

- Dimitriadis, T., Gneiting, T. & Jordan, A. I. (2021). Stable reliability diagrams for
  probabilistic classifiers. *PNAS* 118(8), e2016191118. The CORP decomposition in §3.4.
- Satopää, V. A. et al. (2014). Combining multiple probability predictions using a simple logit
  model. *International Journal of Forecasting* 30(2), 344–356.
- Baron, J. et al. (2014). Two reasons to make aggregated probability forecasts more extreme.
  *Decision Analysis* 11(2), 133–145.

**Prediction markets**

- Le (2026). Decomposing crowd wisdom. arXiv:2602.19520. Horizon- and domain-dependent calibration slopes (§3.4).
- Studies of favourite–longshot effects on Polymarket disagree in direction by domain and horizon
  (e.g. arXiv:2612.15568). The protocol therefore fits, rather than assumes, the market's bias.

**Evaluating forecasters**

- Karger, E. et al. (2025). ForecastBench: a dynamic benchmark of AI forecasting capabilities.
  *ICLR 2025.* arXiv:2409.19839.
- Paleka, D., Goel, S., Geiping, J. & Tramèr, F. (2025). Pitfalls in evaluating language model
  forecasters. arXiv:2506.00723.
- El Lahib et al. (2026). Temporal leakage in search-engine date-filtered web retrieval.
  arXiv:2602.00758.
- Ye et al. (2026). Hindcast: replaying prediction markets to evaluate LLM forecasters.
  arXiv:2607.14051.
