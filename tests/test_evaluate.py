#!/usr/bin/env python3
"""
Evaluation validation: scoring the record, exclusions, settlement divergence,
the dependence DAG, and the readout that refuses to fire below twelve regimes.

Run: python3 tests/test_evaluate.py
Stdlib only.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from spine import (evaluate, ledger, models, params,  # noqa: E402
                   refclass, registry, timeutil)
from spine.evaluate import EvaluationError  # noqa: E402
from spine.models import ReferenceClass  # noqa: E402

PASS, FAIL = [], []
NOW = datetime(2026, 9, 19, 12, 0, 0, tzinfo=timezone.utc)
RC = ReferenceClass("committee_adoption", 1, k=6, n=40, exposure_units=40.0,
                    alpha=1.0, beta=9.0)


def ok(label, cond, detail=""):
    (PASS if cond else FAIL).append(label)
    print(f"  {'PASS' if cond else 'FAIL'}  {label}"
          f"{('  [' + str(detail) + ']') if detail and not cond else ''}")


def raises(fn, exc=Exception):
    try:
        fn()
        return False
    except exc:
        return True
    except Exception:
        return False


def _msg(fn) -> str:
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - the message is the thing under test
        return str(e)
    return ""


def at(**kw):
    return (NOW + timedelta(**kw)).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z")


def build(con, n_regimes=12, per=10, seed=5, market=None, model_noise=0.0):
    """
    A record: contracts, propositions, forecasts, resolutions.

    `market`, if given, is a function (rng, truth) -> market probability, and a
    benchmark price observed at the forecast's own creation time is recorded
    for every forecast. None records no price, as for a research-only family.
    """
    import random
    from spine import ledger as L
    rng = random.Random(seed)
    registry.ingest_markets(con, [{
        "id": "mk-e", "question": "Will it pass?", "end_date": at(days=20),
        "rules_text": "Resolves on the recorded vote.",
        "outcome_token_id": "tok-e"}], jurisdiction="GB", now=at())
    cid = con.execute("SELECT id FROM contracts").fetchone()[0]
    # Built through the real writer, so the fixture exercises the same path the
    # project would use rather than a hand-rolled row that cannot drift with it.
    rule = refclass.declare_selection_rule(
        con, {"family": "committee_adoption", "include": "reported measures"},
        created_at=at(days=-2))
    rcid = refclass.freeze(
        con, class_name="committee_adoption", version=1,
        description="measures reported out of committee",
        members=[refclass.Member(f"c{i}", at(days=-300 + i), 1 if i < 6 else 0)
                 for i in range(40)],
        selection_rule_ref=rule, alpha=1.0, beta=9.0,
        prior_justification="family base rate near 0.10",
        exposure_units=40.0, exposure_unit_name="case-week",
        exposure_window_days=7, censoring_note="right-censored at deadline",
        frozen_at=at(days=-1))

    made = []
    for g in range(n_regimes):
        for i in range(per):
            created = NOW + timedelta(hours=g * 24 + i)
            truth = rng.uniform(0.05, 0.95)
            pid = registry.ensure_proposition(
                con, f"P {g}_{i} passes", "Recorded vote",
                timeutil.iso(created + timedelta(days=9)),
                "committee_adoption", "T1",
                now=timeutil.iso(created))
            base = models.baseline_forecast(RC, time_remaining=1.0)
            shift = (models.logit(truth) - models.logit(base.p_est_bp / 10000)
                     + (rng.gauss(0, model_noise) if model_noise else 0.0))
            # The fixture wants a skilled forecaster, so it lifts the evidence
            # budget B out of the way; B's own behaviour is pinned in
            # tests/test_phase2b.py.
            fc = models.widen_to_floor(
                models.independent_forecast(base, [shift * 0.9],
                                            budget_logodds=10.0),
                L.width_floor(con, pid))
            mh = L.put_manifest(
                con, "forecast_inputs",
                {"q": f"{g}_{i}",
                 "params": params.commit(con, timeutil.iso(created))},
                timeutil.iso(created))
            fh = L.register_forecast(
                con, proposition_id=pid, contract_id=cid, p_est_bp=fc.p_est_bp,
                p_lo_bp=fc.p_lo_bp, p_hi_bp=fc.p_hi_bp,
                uncertainty_method=fc.uncertainty_method,
                p_base_bp=base.p_est_bp, forecast_kind="independent",
                reference_class_version_id=rcid, inputs_manifest_hash=mh,
                model_version="ev-1", regime_id=f"regime{g}",
                created_at=timeutil.iso(created),
                label_available_at=timeutil.iso(created + timedelta(days=10)),
                source="model")
            if market is not None:
                q = min(0.99, max(0.01, market(rng, truth)))
                evaluate.record_benchmark(con, fh, round(q * 10000),
                                          observed_at=timeutil.iso(created),
                                          source="fixture book mid")
            made.append((pid, fh, 1 if rng.random() < truth else 0))
    return cid, made


def main() -> int:
    print("=" * 76)
    print("SPINE EVALUATION VALIDATION")
    print("=" * 76)

    con = ledger.connect(":memory:", create=True)
    cid, made = build(con)

    print("\n[1] Scoring is point-in-time in two senses at once\n")
    # as_of gates BOTH which forecasts exist yet and whether their labels were
    # knowable. The first is easy to overlook and worth pinning: a forecast made
    # after the scoring moment is not part of that record.
    early = evaluate.score_all(con, as_of=at(hours=1))
    ok("a forecast created after the scoring time is not in that record",
       early.total == 2, early.summary())
    ok("...and the two that existed are excluded as unresolved",
       early.excluded.get("unresolved") == 2, early.summary())

    run0 = evaluate.score_all(con, as_of=at(days=20))
    ok("the rest of the record scores as unresolved while no outcomes exist",
       run0.scored == 0 and sum(run0.excluded.values()) == 118, run0.summary())
    ok("the exclusion rate is 100% and says so", run0.exclusion_rate == 1.0)
    ok("the two rows from the earlier pass are not recomputed",
       run0.already_scored == 2, run0.already_scored)
    print(f"        {run0.summary()}")

    for pid, _, outcome in made:
        con.execute(
            "INSERT INTO resolutions(proposition_id, outcome, resolution_source, "
            "resolved_at, recorded_at) VALUES(?,?,?,?,?)",
            (pid, "resolved_yes" if outcome else "resolved_no", "minutes",
             at(days=40), at(days=40)))
    con.commit()

    run1 = evaluate.score_all(con, as_of=at(days=40))
    ok("a resolution arriving later scores the forecast at the new revision",
       run1.scored == 120, run1.summary())
    ok("...without rewriting the earlier exclusion, which stays on the record",
       con.execute("SELECT COUNT(*) FROM scores WHERE scorable=0").fetchone()[0]
       == 120)
    ok("so each forecast now carries two score rows, revision 0 and revision 1",
       con.execute("SELECT COUNT(*) FROM scores").fetchone()[0] == 240)
    ok("and the current score is the one against the live resolution",
       con.execute("SELECT COUNT(*) FROM current_scores WHERE scorable=1")
       .fetchone()[0] == 120)
    ok("scores are append-only",
       raises(lambda: con.execute("UPDATE scores SET brier=0.0 WHERE id=1"),
              sqlite3.IntegrityError))
    print(f"        {run1.summary()}")
    print("        a forecast excluded as unresolved is rescored once the "
          "outcome lands, rather than staying excluded forever")

    print("\n[2] Labels gate scoring the way availability gates retrieval\n")
    con2 = ledger.connect(":memory:", create=True)
    cid2, made2 = build(con2)
    for pid, _, outcome in made2:
        con2.execute(
            "INSERT INTO resolutions(proposition_id, outcome, resolution_source, "
            "resolved_at, recorded_at) VALUES(?,?,?,?,?)",
            (pid, "resolved_yes" if outcome else "resolved_no", "minutes",
             at(days=40), at(days=40)))
    con2.commit()
    # Every forecast exists and is resolved, but no label was knowable yet.
    mid = evaluate.score_all(con2, as_of=at(days=12))
    ok("resolved but not yet knowable is excluded on that ground",
       mid.excluded.get("label_not_available", 0) > 0, mid.summary())
    ok("...while the forecasts whose labels HAVE landed are scored",
       mid.scored > 0 and mid.scored < mid.total, mid.summary())
    ok("the two populations partition the window exactly",
       mid.scored + mid.excluded["label_not_available"] == mid.total,
       mid.summary())
    ok("...and every forecast in the window is accounted for",
       mid.total == con2.execute(
           "SELECT COUNT(*) FROM forecasts WHERE created_at <= ?",
           (at(days=12),)).fetchone()[0])
    print(f"        {mid.summary()}")

    con3 = ledger.connect(":memory:", create=True)
    cid3, made3 = build(con3)
    for i, (pid, _, outcome) in enumerate(made3):
        # A few unscorable outcomes, which must be counted rather than dropped.
        out = ("void" if i % 40 == 0 else
               "disputed" if i % 41 == 0 else
               ("resolved_yes" if outcome else "resolved_no"))
        con3.execute(
            "INSERT INTO resolutions(proposition_id, outcome, resolution_source, "
            "resolved_at, recorded_at) VALUES(?,?,?,?,?)",
            (pid, out, "minutes", at(days=40), at(days=40)))
    con3.commit()
    run3 = evaluate.score_all(con3, as_of=at(days=40))
    ok("void and disputed outcomes are excluded with distinct reasons",
       "void" in run3.excluded and "disputed" in run3.excluded, run3.excluded)
    ok("the exclusion rate is reported next to the score",
       0 < run3.exclusion_rate < 0.1, run3.exclusion_rate)
    ok("every forecast has exactly one score row",
       con3.execute("SELECT COUNT(*) FROM scores").fetchone()[0] == 120)
    ok("an excluded row carries a human-readable reason",
       "voided" in con3.execute(
           "SELECT exclusion_reason FROM scores WHERE exclusion_reason LIKE "
           "'%void%' LIMIT 1").fetchone()[0])
    print(f"        {run3.summary()}")

    print("\n[3] Observations come from the record, not from a list\n")
    obs = evaluate.observations(con3)
    ok("only scorable forecasts become observations",
       len(obs) == run3.scored, (len(obs), run3.scored))
    ok("observations are keyed by proposition, so they can be paired",
       all(o.key.startswith("prop:") for o in obs))
    ok("filtering to a model version that does not exist yields nothing",
       evaluate.observations(con3, model_version="nope") == [])
    ok("filtering to the real model version yields everything",
       len(evaluate.observations(con3, model_version="ev-1")) == len(obs))
    ok("filtering by event family works",
       len(evaluate.observations(con3, event_family="committee_adoption")) == len(obs))
    sl = evaluate.slices(con3)
    ok("slices show what would be averaged over", len(sl) == 1 and sl[0]["n"] == 120,
       sl)
    print(f"        slices: {sl}")

    print("\n[4] The gate needs a declared budget before it will fire\n")
    unplanned = evaluate.evaluate(con3, resamples=800)
    ok("with no plan the gate is NOT EVALUABLE, whatever the data says",
       unplanned.blocked_by is not None and "no evaluation plan" in unplanned.blocked_by,
       unplanned.blocked_by)
    ok("...while the descriptive statistics are still reported",
       unplanned.brier is not None and unplanned.bss is not None)
    ok("...and it does not claim the gate fired", not unplanned.gate_fires)

    ok("a plan with no named declarer is refused",
       raises(lambda: evaluate.declare_plan(con3, n_looks=5, declared_by=" ",
                                            max_regimes=12), EvaluationError))
    ok("a plan with zero looks is refused",
       raises(lambda: evaluate.declare_plan(con3, n_looks=0, declared_by="a",
                                            max_regimes=12), EvaluationError))
    ok("an unknown spending function is refused",
       raises(lambda: evaluate.declare_plan(con3, n_looks=5, declared_by="a",
                                            max_regimes=12, spending="whatever"),
              EvaluationError))
    ok("a plan aiming at fewer than twelve completed regimes is refused (K_R)",
       raises(lambda: evaluate.declare_plan(con3, n_looks=5, declared_by="a",
                                            max_regimes=8), EvaluationError))
    ok("a two-sided-sized alpha of 0.5 or more is refused",
       raises(lambda: evaluate.declare_plan(con3, n_looks=5, declared_by="a",
                                            max_regimes=12, alpha=0.5),
              EvaluationError))
    ok("a market plan without delta_min is refused (no futility rule)",
       raises(lambda: evaluate.declare_plan(con3, n_looks=5, declared_by="a",
                                            max_regimes=12), EvaluationError))
    ok("a non-positive delta_min is refused",
       raises(lambda: evaluate.declare_plan(con3, n_looks=5, declared_by="a",
                                            max_regimes=12, delta_min=0.0),
              EvaluationError))
    ok("an unknown benchmark is refused",
       raises(lambda: evaluate.declare_plan(con3, n_looks=5, declared_by="a",
                                            max_regimes=12, benchmark="vibes"),
              EvaluationError))
    ok("the default one-sided budget is 0.025 (protocol v3 §3.5)",
       __import__("inspect").signature(evaluate.declare_plan)
       .parameters["alpha"].default == 0.025)
    ok("the default benchmark is the market price (R-EVAL-5)",
       __import__("inspect").signature(evaluate.declare_plan)
       .parameters["benchmark"].default == "market")

    # This fixture has no market prices, so it is planned against the base rate.
    plan_id = evaluate.declare_plan(
        con3, n_looks=10, declared_by="analyst-1", max_regimes=36,
        benchmark="base", note="exploratory, against the base rate",
        declared_at=at(days=39))
    ok("a plan declares, recording the protocol version that governs it",
       plan_id > 0 and evaluate.plan_for(con3)["protocol_version"]
       == evaluate.PROTOCOL_VERSION)
    ok("declaring a second plan for the same slice is refused",
       raises(lambda: evaluate.declare_plan(con3, n_looks=50, declared_by="a",
                                            max_regimes=12, delta_min=0.005),
              EvaluationError))
    ok("a plan is immutable — raising the budget after a bad look is the failure "
       "the budget exists to prevent",
       raises(lambda: con3.execute(
           "UPDATE evaluation_plans SET n_looks=99 WHERE id=?", (plan_id,)),
           sqlite3.IntegrityError))
    ok("a plan is never deleted",
       raises(lambda: con3.execute("DELETE FROM evaluation_plans WHERE id=?",
                                   (plan_id,)), sqlite3.IntegrityError))

    ev = evaluate.evaluate(con3, resamples=800)
    ok("with a plan the gate evaluates", ev.blocked_by is None, ev.blocked_by)
    ok("information is completed regimes over K_R, not the look index (R-EVAL-3)",
       abs(ev.information_fraction - 12 / 36) < 1e-12, ev.information_fraction)
    ok("the boundary is the exact Lan-DeMets value at t = 1/3 (3.71), not 1.96",
       abs(ev.z_threshold - 3.7103) < 2e-3, ev.z_threshold)
    ok("the gate statistic is t on k - 1 = 11 df over regime means (R-EVAL-2)",
       ev.df == 11 and ev.t_statistic is not None, (ev.df, ev.t_statistic))
    ok("...and fires exactly when its p-value reaches the nominal 1 - Phi(b)",
       ev.gate_fires == (ev.p_value <= ev.p_nominal))
    ok("the bootstrap is reported beside it as a sensitivity readout",
       ev.bootstrap_lower is not None and ev.bootstrap_upper is not None)
    ok("CORP terms add up exactly: S = MCB - DSC + UNC",
       abs(ev.corp["mcb"] - ev.corp["dsc"] + ev.corp["unc"] - ev.corp["brier"])
       < 1e-12, ev.corp)
    ok("calibration intercept and slope are reported with standard errors",
       ev.calibration is not None and ev.calibration["slope_se"] > 0)
    ok("the anytime-valid harm monitor is reported on every readout",
       ev.harm_lower is not None and ev.harm_lower <= ev.harm_upper)
    ok("an unrecorded look is marked as a dry run", not ev.recorded)
    ok("...and spends nothing",
       evaluate.looks_taken(con3, plan_id) == 0)
    print("        " + ev.summary().replace("\n", "\n        "))

    ev_rec = evaluate.evaluate(con3, resamples=800, record_look=True,
                               looked_at=at(days=40))
    ok("a recorded look is written down", evaluate.looks_taken(con3, plan_id) == 1)
    ok("...and says so", ev_rec.recorded)
    again = evaluate.evaluate(con3, resamples=800)
    ok("a second look with no newly completed regime is refused, not spent",
       again.blocked_by is not None and "no information" in again.blocked_by,
       again.blocked_by)
    ok("a look is append-only",
       raises(lambda: con3.execute(
           "UPDATE evaluation_looks SET fired=1 WHERE plan_id=?", (plan_id,)),
           sqlite3.IntegrityError))
    ok("deleting a look would un-spend alpha, and is refused",
       raises(lambda: con3.execute("DELETE FROM evaluation_looks WHERE plan_id=?",
                                   (plan_id,)), sqlite3.IntegrityError))
    hist = evaluate.look_history(con3, plan_id)
    ok("the look history records the boundary, information, t and p applied",
       len(hist) == 1 and hist[0]["z_threshold"] == ev_rec.z_threshold
       and hist[0]["information_fraction"] == ev_rec.information_fraction
       and hist[0]["df"] == 11 and hist[0]["p_value"] == ev_rec.p_value)

    print("\n[4a] A record that grows: information, boundaries, exhaustion\n")
    # 36 regimes, one a day; labels land ten days after creation. Scoring at
    # day 22, 34 and 46 completes 12, 24 and 36 regimes.
    con7 = ledger.connect(":memory:", create=True)
    _, made7 = build(con7, n_regimes=36, per=3, seed=11)
    for pid, _, outcome in made7:
        evaluate.record_resolution(
            con7, pid, "resolved_yes" if outcome else "resolved_no", "m",
            recorded_at=at(days=9))
    plan7 = evaluate.declare_plan(con7, n_looks=3, declared_by="a",
                                  max_regimes=36, benchmark="base")
    looks7 = []
    for day in (22, 34, 46):
        evaluate.score_all(con7, as_of=at(days=day))
        looks7.append(evaluate.evaluate(con7, as_of=at(days=day), resamples=200,
                                        record_look=True, looked_at=at(days=day)))
    ok("the three looks saw 12, 24 and 36 completed regimes",
       [e.completed_regimes for e in looks7] == [12, 24, 36],
       [(e.completed_regimes, e.blocked_by) for e in looks7])
    ok("...at information 1/3, 2/3 and 1",
       [round(e.information_fraction, 6) for e in looks7]
       == [round(1 / 3, 6), round(2 / 3, 6), 1.0])
    zs = [e.z_threshold for e in looks7]
    ok("the boundaries are the published K = 3 values (3.710, 2.511, 1.993)",
       all(abs(z - r) < 2e-3 for z, r in zip(zs, (3.7103, 2.5114, 1.9930))), zs)
    ok("O'Brien-Fleming boundaries relax toward the final look", zs[0] > zs[-1])
    ok("...and the last is correlation-aware: below the 2.24 a single 2.5% "
       "test at the final look alone would need after two earlier looks",
       zs[-1] < 2.0, zs[-1])
    spent = evaluate.evaluate(con7, as_of=at(days=46), resamples=200)
    ok("a fourth look is refused: the schedule is exhausted",
       "exhausted" in (spent.blocked_by or ""), spent.blocked_by)
    ok("the budget is enforced by the schema too, not only in code",
       raises(lambda: con7.execute(
           "INSERT INTO evaluation_looks(plan_id, look_index, looked_at, "
           "n_observations, n_regimes, point, std_error, z_threshold, "
           "information_fraction, t_statistic, df, p_value, fired, futile) "
           "VALUES(?,4,?,1,1,0.0,0.0,1.0,1.0,0.0,11,0.5,1,0)",
           (plan7, at(days=47))), sqlite3.IntegrityError))
    print(f"        z boundaries: {' '.join(f'{z:.3f}' for z in zs)}")

    print("\n[4a-ii] The budget alpha is not the interval alpha\n")
    con5 = ledger.connect(":memory:", create=True)
    _, made5 = build(con5, n_regimes=12, per=10, seed=5)
    for pid, _, outcome in made5:
        evaluate.record_resolution(
            con5, pid, "resolved_yes" if outcome else "resolved_no", "m",
            recorded_at=at(days=40))
    evaluate.score_all(con5, as_of=at(days=40))
    evaluate.declare_plan(con5, n_looks=10, declared_by="a", alpha=0.20,
                          max_regimes=12, benchmark="base")

    con6 = ledger.connect(":memory:", create=True)
    _, made6 = build(con6, n_regimes=12, per=10, seed=5)
    for pid, _, outcome in made6:
        evaluate.record_resolution(
            con6, pid, "resolved_yes" if outcome else "resolved_no", "m",
            recorded_at=at(days=40))
    evaluate.score_all(con6, as_of=at(days=40))
    evaluate.declare_plan(con6, n_looks=10, declared_by="a", alpha=0.025,
                          max_regimes=12, benchmark="base")

    wide = evaluate.evaluate(con5, resamples=3000)
    narrow = evaluate.evaluate(con6, resamples=3000)
    ok("the reported interval is 95% regardless of the plan's alpha",
       abs((wide.ci_upper - wide.ci_lower) -
           (narrow.ci_upper - narrow.ci_lower)) < 1e-12,
       (wide.ci_upper - wide.ci_lower, narrow.ci_upper - narrow.ci_lower))
    ok("a looser budget gives a LOWER boundary, as it should",
       wide.z_threshold < narrow.z_threshold,
       (wide.z_threshold, narrow.z_threshold))
    ok("...which is the only thing the plan's alpha should change",
       wide.ci_point == narrow.ci_point and wide.p_value == narrow.p_value)
    print(f"        alpha 0.20 -> z {wide.z_threshold:.2f}, "
          f"alpha 0.025 -> z {narrow.z_threshold:.2f}")

    print("\n[4b-i] Below twelve regimes, still refused\n")
    con4 = ledger.connect(":memory:", create=True)
    _, made4 = build(con4, n_regimes=4, per=10, seed=9)
    for pid, _, outcome in made4:
        evaluate.record_resolution(
            con4, pid, "resolved_yes" if outcome else "resolved_no", "m",
            resolved_at=at(days=40), recorded_at=at(days=40))
    evaluate.score_all(con4, as_of=at(days=40))
    evaluate.declare_plan(con4, n_looks=10, declared_by="analyst-1",
                          max_regimes=12, benchmark="base")
    ev4 = evaluate.evaluate(con4, resamples=800)
    ok("four regimes reports descriptive statistics", ev4.brier is not None)
    ok("...and says the gate is NOT EVALUABLE rather than giving an interval",
       ev4.blocked_by is not None and ev4.ci_lower is None, ev4.blocked_by)
    ok("...and does not claim the gate fired", not ev4.gate_fires)
    ok("a refused look spends nothing",
       evaluate.looks_taken(con4, evaluate.plan_for(con4)["id"]) == 0)
    print("        " + ev4.summary().replace("\n", "\n        "))
    ok("an empty record evaluates to nothing, not to zero",
       evaluate.evaluate(ledger.connect(":memory:", create=True)).n == 0)
    ok("calibration is reported separately from skill",
       len(evaluate.calibration(con3)) > 0)
    sl = evaluate.slices(con3)
    ok("slices show what would be averaged over", len(sl) == 1 and sl[0]["n"] == 120,
       sl)

    print("\n[4c] P2 is measured against the market price at the same cutoff\n")
    # The market is noisy around the truth; the model tracks the truth more
    # closely. A model that beats the market here has an edge by construction.
    con8 = ledger.connect(":memory:", create=True)
    _, made8 = build(con8, n_regimes=12, per=30, seed=21,
                     market=lambda r, t: models.expit(models.logit(t)
                                                      + r.gauss(0, 2.0)))
    for pid, _, outcome in made8:
        evaluate.record_resolution(
            con8, pid, "resolved_yes" if outcome else "resolved_no", "m",
            recorded_at=at(days=40))
    evaluate.score_all(con8, as_of=at(days=40))
    evaluate.declare_plan(con8, n_looks=1, declared_by="a", max_regimes=12, delta_min=0.005)
    ev8 = evaluate.evaluate(con8, resamples=500)
    ok("a market plan scores against the recorded price, not the base rate",
       ev8.benchmark == "market" and ev8.blocked_by is None, ev8.blocked_by)
    obs_m = evaluate.observations(con8, benchmark="market")
    obs_b = evaluate.observations(con8, benchmark="base")
    ok("...so the paired differences differ from the base-rate ones",
       len(obs_m) == len(obs_b) and
       any(abs(a.p_base - b.p_base) > 1e-9 for a, b in zip(obs_m, obs_b)))
    ok("a model with a real edge over a noisy market passes the single final look",
       ev8.gate_fires, ev8.summary())
    ok("a benchmark price observed after the forecast is refused",
       raises(lambda: evaluate.record_benchmark(
           con8, made8[0][1], 5000, observed_at=at(days=30), source="late"),
           sqlite3.IntegrityError))
    from spine import ledger as L8
    mc_hash = L8.register_forecast(
        con8, proposition_id=made8[0][0], contract_id=1, p_est_bp=5200,
        p_lo_bp=4800, p_hi_bp=5600, uncertainty_method="market_residual_80",
        p_base_bp=5000, p_market_bp=5100, forecast_kind="market_conditioned",
        reference_class_version_id=1,
        inputs_manifest_hash=L8.put_manifest(
            con8, "forecast_inputs",
            {"q": "mc", "params": params.commit(con8, at(days=41))}, at(days=41)),
        model_version="mc-1", regime_id="regime0", created_at=at(days=41),
        source="model")
    ok("a market-conditioned forecast already carries its price; a second "
       "benchmark price is refused",
       raises(lambda: evaluate.record_benchmark(con8, mc_hash, 5000,
                                                observed_at=at(days=41),
                                                source="x"), EvaluationError))
    print("        " + ev8.summary().replace("\n", "\n        "))

    print("\n[4d] An exclusion rate above 10% makes a slice not evaluable\n")
    # Half the forecasts have no market price recorded. Scoring only the half
    # that do would be a comparison on a selected sample.
    con9 = ledger.connect(":memory:", create=True)
    _, made9 = build(con9, n_regimes=12, per=6, seed=23)
    for i, (pid, fh, outcome) in enumerate(made9):
        if i % 2 == 0:
            evaluate.record_benchmark(con9, fh, 5000, observed_at=at(days=-1),
                                      source="fixture")
        evaluate.record_resolution(
            con9, pid, "resolved_yes" if outcome else "resolved_no", "m",
            recorded_at=at(days=40))
    evaluate.score_all(con9, as_of=at(days=40))
    evaluate.declare_plan(con9, n_looks=1, declared_by="a", max_regimes=12, delta_min=0.005)
    ev9 = evaluate.evaluate(con9, resamples=200)
    ok("missing benchmark prices count as exclusions",
       abs(ev9.exclusion_rate - 0.5) < 1e-9, ev9.exclusion_rate)
    ok("...and at 50% the slice is NOT EVALUABLE (R-EVAL-7)",
       ev9.blocked_by is not None and "exclusion rate" in ev9.blocked_by,
       ev9.blocked_by)

    print("\n[4e] The harm monitor sees a model losing to the price\n")
    # The market quotes the truth; the model adds noise. It should lose.
    con10 = ledger.connect(":memory:", create=True)
    _, made10 = build(con10, n_regimes=12, per=40, seed=29,
                      market=lambda r, t: t, model_noise=1.5)
    for pid, _, outcome in made10:
        evaluate.record_resolution(
            con10, pid, "resolved_yes" if outcome else "resolved_no", "m",
            recorded_at=at(days=40))
    evaluate.score_all(con10, as_of=at(days=40))
    evaluate.declare_plan(con10, n_looks=4, declared_by="a", max_regimes=24,
                          delta_min=0.005)
    ev10 = evaluate.evaluate(con10, resamples=200)
    ok("a model worse than the market is flagged by the anytime-valid monitor",
       ev10.harm and ev10.harm_upper < 0, (ev10.harm_lower, ev10.harm_upper))
    ok("...and the gate does not fire", not ev10.gate_fires)
    ok("futility: the 90% upper bound is below Delta_min, so stopping is "
       "recommended (R-EVAL-10)", ev10.futile and ev10.futility_bound < 0.005,
       ev10.futility_bound)
    print("        " + ev10.summary().replace("\n", "\n        "))

    print("\n[4b] A non-canonical timestamp is refused where it is committed\n")
    from spine import ledger as L
    cid5, _ = build(ledger.connect(":memory:", create=True), n_regimes=1, per=1)
    con5 = ledger.connect(":memory:", create=True)
    build(con5, n_regimes=1, per=1)
    mh5 = L.put_manifest(con5, "forecast_inputs",
                         {"q": "tz", "params": params.commit(con5, at(days=1))},
                         at(days=1))
    kw = dict(proposition_id=1, contract_id=1, p_est_bp=5000, p_lo_bp=4000,
              p_hi_bp=6000, uncertainty_method="shifted_plus_model_risk",
              p_base_bp=5000, forecast_kind="independent",
              reference_class_version_id=1, inputs_manifest_hash=mh5,
              model_version="ev-1", regime_id="r", source="model")
    ok("a whole-second created_at is refused with an explanation, not a CHECK error",
       "invisible to a decision" in _msg(
           lambda: L.register_forecast(con5, created_at="2026-09-21T00:00:00Z", **kw)))
    ok("a non-canonical label_available_at is refused too",
       raises(lambda: L.register_forecast(
           con5, created_at=at(days=2), label_available_at="2026-10-01T00:00:00Z",
           **kw), L.LedgerError))
    ok("the canonical form is accepted",
       len(L.register_forecast(con5, created_at=at(days=2),
                               label_available_at=at(days=12), **kw)) == 64)

    print("\n[5] Settlement is the economic outcome and may disagree\n")
    evaluate.record_settlement(con3, cid3, "settled", 1.0, settled_at=at(days=41))
    ok("a settlement records", con3.execute(
        "SELECT payout_per_share FROM settlements WHERE contract_id=?",
        (cid3,)).fetchone()[0] == 1.0)
    prop_yes = next(p for p, _, o in made3 if o == 1)
    registry.bind(con3, prop_yes, cid3, "exact", "test", now=at())
    ok("a matching settlement shows no divergence",
       evaluate.settlement_divergence(con3) == []
       or con3.execute("SELECT outcome FROM resolutions WHERE proposition_id=?",
                       (prop_yes,)).fetchone()[0] != "resolved_yes")

    evaluate.record_settlement(con3, cid3, "settled", 0.5,
                               note="UMA resolved Unknown")
    div = evaluate.settlement_divergence(con3)
    ok("a UMA 50/50 on a cleanly resolved proposition IS a divergence",
       len(div) >= 1, div)
    ok("...and the binding quality travels with it",
       div and div[0]["match_quality"] == "exact")
    ok("the payout is not forced to agree with the research outcome",
       con3.execute("SELECT payout_per_share FROM settlements WHERE contract_id=?",
                    (cid3,)).fetchone()[0] == 0.5)
    ok("a payout outside [0,1] is refused by the schema",
       raises(lambda: evaluate.record_settlement(con3, cid3, "settled", 1.5),
              sqlite3.IntegrityError))
    print(f"        divergence: {div[0] if div else 'none'}")

    print("\n[5b] A corrected outcome is a revision, not a replacement\n")
    pid_r = made3[1][0]
    con3.execute("DELETE FROM scores WHERE forecast_id IN "
                 "(SELECT id FROM forecasts WHERE proposition_id=?)", (pid_r,))
    con3.commit()
    hist0 = evaluate.resolution_history(con3, pid_r)
    ok("the first resolution is revision 1", hist0[0]["revision"] == 1)
    ok("recording a second first-resolution is refused",
       raises(lambda: evaluate.record_resolution(con3, pid_r, "resolved_no", "x"),
              EvaluationError))
    ok("a revision with no adjudicator is refused",
       raises(lambda: evaluate.revise_resolution(
           con3, pid_r, "resolved_no", adjudication="changed my mind",
           adjudicator=""), EvaluationError))
    rid = evaluate.revise_resolution(
        con3, pid_r, "resolved_no",
        adjudication="UMA dispute upheld; the recorded vote was procedural",
        adjudicator="analyst-2", recorded_at=at(days=45))
    ok("a revision records", rid > 0)
    hist = evaluate.resolution_history(con3, pid_r)
    ok("both revisions are on the record", len(hist) == 2, hist)
    ok("the original outcome is still readable at revision 1",
       hist[0]["outcome"] == hist0[0]["outcome"] and hist[1]["outcome"] == "resolved_no",
       (hist[0]["outcome"], hist[1]["outcome"]))
    ok("the revision carries its reason and adjudicator",
       hist[1]["adjudicator"] == "analyst-2" and hist[1]["adjudication"])
    ok("the current view shows only the newest",
       con3.execute("SELECT outcome FROM current_resolutions WHERE proposition_id=?",
                    (pid_r,)).fetchone()[0] == "resolved_no")
    ok("resolutions are append-only",
       raises(lambda: con3.execute(
           "UPDATE resolutions SET outcome='void' WHERE proposition_id=?", (pid_r,)),
           sqlite3.IntegrityError))
    ok("a resolution is never deleted",
       raises(lambda: con3.execute(
           "DELETE FROM resolutions WHERE proposition_id=?", (pid_r,)),
           sqlite3.IntegrityError))
    ok("revising a proposition that was never resolved is refused",
       raises(lambda: evaluate.revise_resolution(
           con3, 99999, "resolved_no", adjudication="x", adjudicator="y"),
           EvaluationError))

    # Scores against the superseded revision are reported, not silently redone.
    evaluate.score_all(con3, as_of=at(days=46))
    evaluate.revise_resolution(
        con3, made3[2][0], "void",
        adjudication="the question was unresolvable as written",
        adjudicator="analyst-2", recorded_at=at(days=47))
    stale = evaluate.stale_scores(con3)
    ok("a forecast scored against a superseded revision is reported as stale",
       len(stale) == 1 and stale[0]["proposition_id"] == made3[2][0], stale)
    ok("...and says which revision it was scored against",
       stale[0]["scored_against"] < stale[0]["current_revision"])
    evaluate.score_all(con3, as_of=at(days=48))
    ok("rescoring clears it", evaluate.stale_scores(con3) == [])
    ok("...by adding a row, not by changing one",
       con3.execute("SELECT COUNT(*) FROM scores WHERE forecast_id=("
                    "SELECT id FROM forecasts WHERE proposition_id=? LIMIT 1)",
                    (made3[2][0],)).fetchone()[0] == 2)
    print(f"        {evaluate.resolution_history(con3, pid_r)[1]['adjudication']}")

    print("\n[6] Score correlation is not loss correlation\n")
    hashes = [h for _, h, _ in made3[:4]]
    evaluate.link(con3, hashes[0], hashes[1], conditional_prob=0.7,
                  dependence_kind="score", correlation=0.6, created_at=at())
    evaluate.link(con3, hashes[1], hashes[2], conditional_prob=0.6,
                  dependence_kind="score", correlation=0.5, created_at=at())
    ok("dependence is transitive along one kind",
       evaluate.dependents(con3, hashes[0], "score") == sorted(hashes[1:3]))
    ok("a different dependence kind is a different graph",
       evaluate.dependents(con3, hashes[0], "loss") == [])
    evaluate.link(con3, hashes[2], hashes[0], conditional_prob=0.5,
                  dependence_kind="loss", correlation=0.9, created_at=at())
    ok("...so the same pair may cycle in one kind and not the other",
       evaluate.dependents(con3, hashes[2], "loss") == [hashes[0]])
    ok("a cycle within one kind is refused",
       raises(lambda: evaluate.link(
           con3, hashes[2], hashes[0], conditional_prob=0.5,
           dependence_kind="score", correlation=0.9), sqlite3.IntegrityError))
    ok("an unknown dependence kind is refused",
       raises(lambda: evaluate.link(con3, hashes[0], hashes[3],
                                    conditional_prob=0.5,
                                    dependence_kind="vibes", correlation=0.1),
              EvaluationError))
    ok("a self-edge is refused",
       raises(lambda: evaluate.link(con3, hashes[0], hashes[0],
                                    conditional_prob=0.5,
                                    dependence_kind="score", correlation=0.1),
              sqlite3.IntegrityError))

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
