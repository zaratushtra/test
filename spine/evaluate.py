"""
Closing the loop: resolutions to scores, and scores to a verdict.

Three tables the project defined and never populated — `scores`, `settlements`,
`forecast_edges` — plus the step nobody had written: building `Observation`s
*from the database* rather than from a list someone assembled by hand. Until
now `spine/scoring.py` could score anything except the record.

Four disciplines, each the difference between a real number and a flattering one.

**A forecast is scored against its proposition, not its contract.** Research
outcome and economic settlement are separate objects (§10.1). A contract that
settled at 0.50 under a UMA "Unknown" has an economic result and no research
result; a proposition can resolve cleanly while its contract is still disputed.
Conflating them lets a position vanish from P&L or an outcome vanish from Brier,
depending which way you lean.

**Exclusions are counted, never dropped.** Every unscorable forecast gets a row
with a reason. Silently skipping them shrinks the denominator, and a shrinking
denominator makes skill look better — so the exclusion rate is reported next to
the score, and a high one is itself the finding.

**Nothing is scored before its label was knowable.** `label_available_at` gates
scoring the same way `available_for_decision_at` gates retrieval.

**Comparisons are within (kind, model version).** A Brier average over a mixed
bag of independent and market-conditioned forecasts from three model versions
measures the mixture, not the method.
"""

from __future__ import annotations

import math
import sqlite3
import statistics
from dataclasses import dataclass, field

from . import anytime, sequential, timeutil
from .scoring import (
    MIN_REGIMES,
    Observation,
    ScoringError,
    brier,
    bss,
    calibration_curve,
    calibration_slope,
    corp_decomposition,
    estimate_r_between,
    murphy,
    n_eff_ceiling,
    regime_bootstrap_ci,
    regime_t_test,
)

# One timestamp format for the whole project. spine/timeutil.py has the
# lexicographic-ordering bug that made this non-negotiable.
_now = timeutil.now

SCORABLE_OUTCOMES = {"resolved_yes", "resolved_no"}

# The protocol a plan is declared under, and governed by to its end (R-GOV-3).
# tests/test_docs.py checks it against the protocol document's title.
PROTOCOL_VERSION = "3"

# Protocol v3 R-EVAL-7: above this share excluded, a slice is not evaluable.
MAX_EXCLUSION_RATE = 0.10

# Protocol v3 R-EVAL-10: futility compares this one-sided upper bound to Delta_min.
FUTILITY_LEVEL = 0.90

BENCHMARKS = ("market", "base")

# Why a forecast could not be scored. Each is a row in `scores`, not a silence.
EXCLUSIONS = {
    "void": "the proposition was voided; there is no outcome to score against",
    "disputed": "the outcome is disputed and not yet adjudicated",
    "unresolvable": "the proposition cannot be resolved as written",
    "unresolved": "no resolution recorded yet",
    "label_not_available": "the outcome was not yet knowable at the scoring time",
}


class EvaluationError(RuntimeError):
    """An evaluation step would have produced a number that means something else."""


# ---------------------------------------------------------------------------
# scoring the record
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ScoringRun:
    scored: int
    excluded: dict[str, int] = field(default_factory=dict)
    already_scored: int = 0

    @property
    def total(self) -> int:
        return self.scored + sum(self.excluded.values()) + self.already_scored

    @property
    def exclusion_rate(self) -> float:
        considered = self.scored + sum(self.excluded.values())
        return sum(self.excluded.values()) / considered if considered else 0.0

    def summary(self) -> str:
        s = (f"{self.scored} scored, {sum(self.excluded.values())} excluded "
             f"({self.exclusion_rate:.0%}), {self.already_scored} already had scores")
        if self.excluded:
            s += " — " + ", ".join(f"{n} {r}" for r, n in
                                   sorted(self.excluded.items(), key=lambda kv: -kv[1]))
        return s


def score_all(con: sqlite3.Connection, as_of: str | None = None) -> ScoringRun:
    """
    Write a `scores` row for every forecast, scorable or not.

    Already-scored forecasts are left alone rather than recomputed. A score that
    silently changes is worse than no score: the whole point of the hash chain
    upstream is that the record does not move, and a scoring pass that rewrote
    history would undo it one table lower down.
    """
    ts = timeutil.canonical(as_of) if as_of else _now()
    # Revision 0 means "no resolution yet", so an unresolved forecast scored now
    # and resolved later is rescored at revision 1 rather than left behind.
    rows = con.execute(
        """SELECT f.id, f.p_est_bp, f.label_available_at, r.outcome,
                  COALESCE(r.revision, 0) AS rev
           FROM forecasts f
           LEFT JOIN current_resolutions r ON r.proposition_id = f.proposition_id
           WHERE f.created_at <= ?
             AND NOT EXISTS (SELECT 1 FROM scores s
                             WHERE s.forecast_id = f.id
                               AND s.resolution_revision = COALESCE(r.revision, 0))
           ORDER BY f.id""", (ts,)).fetchall()
    already = con.execute("SELECT COUNT(*) FROM scores").fetchone()[0]

    scored = 0
    excluded: dict[str, int] = {}

    for fid, p_est_bp, label_at, outcome, rev in rows:
        reason = None
        if outcome is None:
            reason = "unresolved"
        elif outcome not in SCORABLE_OUTCOMES:
            reason = outcome
        elif label_at is not None and label_at > ts:
            reason = "label_not_available"

        if reason == "label_not_available":
            # Counted, never written. A row here would be permanent: scores are
            # keyed by (forecast, resolution revision), so a later pass would
            # see this forecast as already scored and never score it once its
            # label landed. Measured before this fix: 19 of 24 forecasts stayed
            # excluded for good, a sample selected for early-resolving outcomes.
            excluded[reason] = excluded.get(reason, 0) + 1
            continue
        if reason:
            excluded[reason] = excluded.get(reason, 0) + 1
            con.execute(
                "INSERT INTO scores(forecast_id, resolution_revision, brier, "
                "scorable, exclusion_reason, computed_at) VALUES(?,?,NULL,0,?,?)",
                (fid, rev, EXCLUSIONS.get(reason, reason), ts))
            continue

        y = 1.0 if outcome == "resolved_yes" else 0.0
        b = (p_est_bp / 10000.0 - y) ** 2
        con.execute(
            "INSERT INTO scores(forecast_id, resolution_revision, brier, scorable, "
            "exclusion_reason, computed_at) VALUES(?,?,?,1,NULL,?)",
            (fid, rev, b, ts))
        scored += 1

    con.commit()
    return ScoringRun(scored, excluded, already)


def observations(
    con: sqlite3.Connection,
    as_of: str | None = None,
    *,
    benchmark: str = "base",
    forecast_kind: str | None = None,
    model_version: str | None = None,
    event_family: str | None = None,
) -> list[Observation]:
    """
    Scorable observations from the record, keyed by proposition for pairing.

    `benchmark` chooses what each forecast is compared with: 'market' is the
    contemporaneous price (protocol v3 R-EVAL-5, the P2 primary estimand),
    taken from the forecast's own conditioning price or its recorded
    `forecast_benchmarks` row; 'base' is the reference-class baseline. A
    forecast with no market price has no 'market' observation, and
    `benchmark_coverage()` counts those, because a comparison that quietly
    drops the forecasts it has no price for is choosing its sample.

    Filters are offered because comparing across them is the error: a Brier
    average over two model versions measures the mixture. Passing none is
    allowed and is the right thing for an overall calibration plot, which is a
    different question from a skill comparison.
    """
    if benchmark not in BENCHMARKS:
        raise EvaluationError(f"benchmark must be one of {BENCHMARKS}, got {benchmark!r}")
    bench_col = ("COALESCE(f.p_market_bp, b.p_market_bp)" if benchmark == "market"
                 else "f.p_base_bp")
    sql = f"""SELECT f.p_est_bp, {bench_col}, f.regime_id, f.proposition_id,
                    r.outcome
             FROM forecasts f
             JOIN current_scores s ON s.forecast_id = f.id AND s.scorable = 1
             JOIN current_resolutions r ON r.proposition_id = f.proposition_id
             JOIN propositions pr ON pr.id = f.proposition_id
             LEFT JOIN forecast_benchmarks b ON b.forecast_id = f.id
             WHERE {bench_col} IS NOT NULL"""
    args: list = []
    sql, args = _filtered(sql, args, as_of, forecast_kind, model_version,
                          event_family, as_of_col="s.computed_at")
    sql += " ORDER BY r.recorded_at, f.id"

    out = []
    for p_est, p_bench, regime, prop_id, outcome in con.execute(sql, args):
        out.append(Observation(
            p=p_est / 10000.0,
            outcome=1 if outcome == "resolved_yes" else 0,
            p_base=p_bench / 10000.0,
            regime_id=regime,
            key=f"prop:{prop_id}"))
    return out


def _filtered(sql, args, as_of, forecast_kind, model_version, event_family,
              *, as_of_col):
    args = list(args)
    if as_of:
        sql += f" AND {as_of_col} <= ?"
        args.append(as_of)
    if forecast_kind:
        sql += " AND f.forecast_kind = ?"
        args.append(forecast_kind)
    if model_version:
        sql += " AND f.model_version = ?"
        args.append(model_version)
    if event_family:
        sql += " AND pr.event_family = ?"
        args.append(event_family)
    return sql, args


def record_benchmark(
    con: sqlite3.Connection,
    forecast_hash: str,
    p_market_bp: int,
    observed_at: str,
    source: str,
    recorded_at: str | None = None,
) -> None:
    """
    Record the market price an independent forecast is scored against.

    The price must have been observed no later than the forecast (the schema
    refuses otherwise): the benchmark is the price at the same information
    cutoff, never a later one that had more to go on.
    """
    row = con.execute("SELECT id, forecast_kind FROM forecasts WHERE forecast_hash=?",
                      (forecast_hash,)).fetchone()
    if not row:
        raise EvaluationError(f"no forecast {forecast_hash[:12]}...")
    if row[1] == "market_conditioned":
        raise EvaluationError(
            "a market-conditioned forecast already carries the price it was "
            "conditioned on; a second benchmark price would be a second answer")
    con.execute(
        "INSERT INTO forecast_benchmarks(forecast_id, p_market_bp, observed_at, "
        "source, recorded_at) VALUES (?,?,?,?,?)",
        (row[0], p_market_bp, timeutil.canonical(observed_at), source,
         timeutil.canonical(recorded_at) if recorded_at else _now()))
    con.commit()


def slice_accounting(
    con: sqlite3.Connection,
    as_of: str | None = None,
    *,
    benchmark: str = "base",
    forecast_kind: str | None = None,
    model_version: str | None = None,
    event_family: str | None = None,
) -> dict:
    """
    What happened to every forecast in a slice, and which regimes are complete.

    A regime is **complete** when none of its forecasts is still unresolved:
    each one is scored or excluded. Information fraction counts completed
    regimes (R-EVAL-3). Using a regime before it completes would let its
    early-resolving forecasts, which are not a random subset, stand for it.

    The exclusion rate is over forecasts that reached an outcome or were
    excluded, and it counts a missing benchmark price as an exclusion: a
    forecast that cannot be compared is not part of the comparison, and if
    that happens often the comparison is of a selected sample (R-EVAL-7).
    """
    if benchmark not in BENCHMARKS:
        raise EvaluationError(f"benchmark must be one of {BENCHMARKS}, got {benchmark!r}")
    sql = """SELECT f.regime_id, s.scorable, s.exclusion_reason,
                    COALESCE(f.p_market_bp, b.p_market_bp) AS mkt
             FROM forecasts f
             LEFT JOIN current_scores s ON s.forecast_id = f.id
             JOIN propositions pr ON pr.id = f.proposition_id
             LEFT JOIN forecast_benchmarks b ON b.forecast_id = f.id
             WHERE 1=1"""
    sql, args = _filtered(sql, [], as_of, forecast_kind, model_version,
                          event_family, as_of_col="f.created_at")
    # Not yet knowable: the regime is still running. A disputed outcome is an
    # exclusion (protocol v3 §12.1), not a wait, or one long dispute could hold
    # a regime open indefinitely.
    pending_reasons = {EXCLUSIONS["unresolved"], EXCLUSIONS["label_not_available"]}
    regimes: dict[str, bool] = {}
    counts = {"scored": 0, "excluded": 0, "pending": 0, "no_benchmark": 0}
    for regime, scorable, reason, mkt in con.execute(sql, args):
        regimes.setdefault(regime, True)
        if scorable is None:            # no score yet: label not yet knowable
            counts["pending"] += 1
            regimes[regime] = False
        elif scorable:
            if benchmark == "market" and mkt is None:
                counts["no_benchmark"] += 1
            else:
                counts["scored"] += 1
        elif reason in pending_reasons:
            counts["pending"] += 1
            regimes[regime] = False
        else:
            counts["excluded"] += 1
    settled = counts["scored"] + counts["excluded"] + counts["no_benchmark"]
    counts["exclusion_rate"] = ((counts["excluded"] + counts["no_benchmark"]) / settled
                                if settled else 0.0)
    counts["complete_regimes"] = sorted(r for r, c in regimes.items() if c)
    counts["regimes"] = len(regimes)
    return counts


def record_resolution(
    con: sqlite3.Connection,
    proposition_id: int,
    outcome: str,
    resolution_source: str,
    resolved_at: str | None = None,
    recorded_at: str | None = None,
) -> int:
    """The first resolution of a proposition. A second one must be a revision."""
    if con.execute("SELECT 1 FROM resolutions WHERE proposition_id=?",
                   (proposition_id,)).fetchone():
        raise EvaluationError(
            f"proposition {proposition_id} is already resolved; a correction is a "
            "revision (revise_resolution), which keeps the original on the record")
    cur = con.execute(
        """INSERT INTO resolutions
           (proposition_id, revision, outcome, resolution_source, resolved_at,
            recorded_at) VALUES (?,1,?,?,?,?)""",
        (proposition_id, outcome, resolution_source,
         timeutil.canonical(resolved_at) if resolved_at else None,
         timeutil.canonical(recorded_at) if recorded_at else _now()))
    con.commit()
    return cur.lastrowid


def revise_resolution(
    con: sqlite3.Connection,
    proposition_id: int,
    outcome: str,
    *,
    adjudication: str,
    adjudicator: str,
    resolution_source: str | None = None,
    resolved_at: str | None = None,
    recorded_at: str | None = None,
) -> int:
    """
    Correct an outcome by adding a revision. The original stays.

    A disputed outcome later adjudicated is the case this exists for. Replacing
    the row would erase the fact that the outcome was ever in doubt — which is
    precisely what §7.3 forbids for claims, and there is no reason the rule
    weakens one table over. The revision requires a written reason and a named
    adjudicator, and the schema refuses it without both.

    Existing scores are **not** rewritten. They were correct against the
    revision they name; `score_all()` will add new rows against this one, and
    `stale_scores()` lists what is waiting until it runs.
    """
    if not adjudication.strip() or not adjudicator.strip():
        raise EvaluationError(
            "a revision needs both a written reason and a named adjudicator")
    row = con.execute(
        "SELECT MAX(revision), resolution_source FROM resolutions "
        "WHERE proposition_id=?", (proposition_id,)).fetchone()
    if not row or row[0] is None:
        raise EvaluationError(
            f"proposition {proposition_id} has no resolution to revise")
    cur = con.execute(
        """INSERT INTO resolutions
           (proposition_id, revision, outcome, resolution_source, resolved_at,
            recorded_at, adjudication, adjudicator)
           VALUES (?,?,?,?,?,?,?,?)""",
        (proposition_id, row[0] + 1, outcome, resolution_source or row[1],
         timeutil.canonical(resolved_at) if resolved_at else None,
         timeutil.canonical(recorded_at) if recorded_at else _now(),
         adjudication, adjudicator))
    con.commit()
    return cur.lastrowid


def resolution_history(con: sqlite3.Connection, proposition_id: int) -> list[dict]:
    """Every revision, oldest first. The audit trail a replacement would have destroyed."""
    cur = con.execute(
        "SELECT revision, outcome, resolution_source, resolved_at, recorded_at, "
        "       adjudication, adjudicator FROM resolutions "
        "WHERE proposition_id=? ORDER BY revision", (proposition_id,))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def stale_scores(con: sqlite3.Connection) -> list[dict]:
    """
    Forecasts whose newest score predates the newest resolution revision.

    Reported rather than fixed on read: the number of forecasts a correction
    disturbed is itself worth seeing, and a function that quietly recomputed
    would hide it.
    """
    cur = con.execute(
        """SELECT f.id AS forecast_id, f.proposition_id,
                  s.resolution_revision AS scored_against,
                  r.revision AS current_revision
           FROM forecasts f
           JOIN current_scores s ON s.forecast_id = f.id
           JOIN current_resolutions r ON r.proposition_id = f.proposition_id
           WHERE s.resolution_revision < r.revision
           ORDER BY f.id""")
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# settlement: the economic outcome, kept separate
# ---------------------------------------------------------------------------

def record_settlement(
    con: sqlite3.Connection,
    contract_id: int,
    settlement_state: str,
    payout_per_share: float,
    settled_at: str | None = None,
    note: str | None = None,
    recorded_at: str | None = None,
) -> int:
    """
    Record what a contract actually paid.

    Deliberately accepts a payout that disagrees with the research outcome. A
    UMA "Unknown" settles at 0.50 on a proposition that resolved cleanly YES,
    and forcing consistency here would erase exactly the discrepancy worth
    knowing about — `settlement_divergence()` is for finding those, not for
    preventing them.
    """
    cur = con.execute(
        """INSERT OR REPLACE INTO settlements
           (contract_id, settlement_state, payout_per_share, settled_at,
            recorded_at, note)
           VALUES (?,?,?,?,?,?)""",
        (contract_id, settlement_state, payout_per_share, settled_at,
         timeutil.canonical(recorded_at) if recorded_at else _now(), note))
    con.commit()
    return cur.lastrowid


def settlement_divergence(con: sqlite3.Connection) -> list[dict]:
    """
    Contracts whose payout disagrees with the research outcome of the
    proposition bound to them.

    Every row here is a case where the instrument did not measure the question —
    the concrete version of §10.1's "material mismatch", found after the fact
    instead of argued about beforehand.
    """
    cur = con.execute(
        """SELECT c.id AS contract_id, c.market_id, s.settlement_state,
                  s.payout_per_share, r.outcome, b.match_quality
           FROM settlements s
           JOIN contracts c ON c.id = s.contract_id
           JOIN proposition_contract_binding b ON b.contract_id = c.id
           JOIN current_resolutions r ON r.proposition_id = b.proposition_id
           WHERE (r.outcome = 'resolved_yes' AND s.payout_per_share < 1.0)
              OR (r.outcome = 'resolved_no'  AND s.payout_per_share > 0.0)
           ORDER BY c.id""")
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# the forecast DAG
# ---------------------------------------------------------------------------

def link(
    con: sqlite3.Connection,
    parent_hash: str,
    child_hash: str,
    *,
    conditional_prob: float,
    dependence_kind: str,
    correlation: float,
    created_at: str | None = None,
) -> None:
    """
    Record that two forecasts are not independent.

    `dependence_kind` is not decoration. **Score correlation is not loss
    correlation**: two forecasts can be scored almost identically and lose money
    at different times, or be scored independently and blow up together. The
    schema keeps a separate DAG per kind and refuses a cycle within each, so
    "these are correlated" is always a statement about *which* correlation.
    """
    if dependence_kind not in ("score", "loss", "evidence"):
        raise EvaluationError(
            f"dependence_kind must be score/loss/evidence, got {dependence_kind!r}")
    con.execute(
        """INSERT INTO forecast_edges
           (parent_hash, child_hash, conditional_prob, dependence_kind,
            correlation, created_at)
           VALUES (?,?,?,?,?,?)""",
        (parent_hash, child_hash, conditional_prob, dependence_kind, correlation,
         timeutil.canonical(created_at) if created_at else _now()))
    con.commit()


def dependents(con: sqlite3.Connection, forecast_hash: str,
               dependence_kind: str) -> list[str]:
    """Everything reachable from a forecast along one kind of dependence."""
    cur = con.execute(
        """WITH RECURSIVE reach(n) AS (
               SELECT child_hash FROM forecast_edges
               WHERE parent_hash = ? AND dependence_kind = ?
               UNION
               SELECT e.child_hash FROM forecast_edges e
               JOIN reach r ON e.parent_hash = r.n
               WHERE e.dependence_kind = ?
           ) SELECT n FROM reach ORDER BY n""",
        (forecast_hash, dependence_kind, dependence_kind))
    return [r[0] for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# the readout
# ---------------------------------------------------------------------------

ALL_SLICES = "*"


def slice_key(forecast_kind: str | None = None, model_version: str | None = None,
              event_family: str | None = None) -> str:
    """The identity of a slice, as an evaluation plan names it."""
    if not any((forecast_kind, model_version, event_family)):
        return ALL_SLICES
    return "|".join((forecast_kind or "*", model_version or "*",
                     event_family or "*"))


def declare_plan(
    con: sqlite3.Connection,
    *,
    n_looks: int,
    declared_by: str,
    max_regimes: int,
    alpha: float = 0.025,
    spending: str = "obrien_fleming",
    benchmark: str = "market",
    delta_min: float | None = None,
    note: str | None = None,
    declared_at: str | None = None,
    **slice_filters,
) -> int:
    """
    Declare, before looking, how a slice will be tested.

    This is the decision §3.6 says must be made in advance, made enforceable.
    The plan names the number of looks, the planned number of completed
    regimes `max_regimes` (K_R, which sets the information fraction), the
    one-sided total `alpha`, the spending function, the `benchmark`, the
    smallest effect worth having `delta_min` for futility, and the protocol
    version that governs it. It is immutable and undeletable by trigger:
    raising the budget after a disappointing look is the exact failure the
    budget exists to prevent.
    """
    if n_looks < 1:
        raise EvaluationError("a plan needs at least one look")
    if not declared_by.strip():
        raise EvaluationError(
            "a plan must name who declared it; an anonymous plan is a plan "
            "nobody is accountable for")
    if max_regimes < MIN_REGIMES:
        raise EvaluationError(
            f"a plan must aim for at least {MIN_REGIMES} completed regimes "
            f"(K_R), got {max_regimes}: below that no look is valid at all")
    if benchmark not in BENCHMARKS:
        raise EvaluationError(f"benchmark must be one of {BENCHMARKS}, got {benchmark!r}")
    if not 0.0 < alpha < 0.5:
        raise EvaluationError(f"one-sided alpha must be in (0, 0.5), got {alpha}")
    if spending not in sequential.SPENDING:
        raise EvaluationError(
            f"unknown spending function {spending!r}; choose from "
            f"{sorted(sequential.SPENDING)}")
    if delta_min is not None and not (math.isfinite(delta_min) and delta_min > 0):
        raise EvaluationError(
            f"delta_min must be a positive Brier improvement, got {delta_min}")
    if benchmark == "market" and delta_min is None:
        raise EvaluationError(
            "a plan against the market (the P2 primary) must declare delta_min, "
            "the smallest improvement worth having: without it there is no "
            "futility rule and the plan can only run to its last look")
    key = slice_key(**slice_filters)
    if con.execute("SELECT 1 FROM evaluation_plans WHERE slice_key=?",
                   (key,)).fetchone():
        raise EvaluationError(
            f"slice {key!r} already has a plan. It is immutable on purpose — "
            "to test something else, declare a plan for a different slice")
    cur = con.execute(
        """INSERT INTO evaluation_plans
           (slice_key, n_looks, alpha, spending, max_regimes, benchmark,
            delta_min, protocol_version, declared_at, declared_by, note)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (key, n_looks, alpha, spending, max_regimes, benchmark, delta_min,
         PROTOCOL_VERSION,
         timeutil.canonical(declared_at) if declared_at else _now(),
         declared_by, note))
    con.commit()
    return cur.lastrowid


_PLAN_COLS = ["id", "slice_key", "n_looks", "alpha", "spending", "max_regimes",
              "benchmark", "delta_min", "protocol_version", "declared_at",
              "declared_by", "note"]


def plan_for(con: sqlite3.Connection, **slice_filters) -> dict | None:
    """The plan governing a slice, or None. Falls back to the whole-record plan."""
    for key in (slice_key(**slice_filters), ALL_SLICES):
        row = con.execute(
            "SELECT id, slice_key, n_looks, alpha, spending, max_regimes, "
            "       benchmark, delta_min, protocol_version, declared_at, "
            "       declared_by, note FROM evaluation_plans WHERE slice_key=?",
            (key,)).fetchone()
        if row:
            return dict(zip(_PLAN_COLS, row))
    return None


def looks_taken(con: sqlite3.Connection, plan_id: int) -> int:
    return con.execute(
        "SELECT COUNT(*) FROM evaluation_looks WHERE plan_id=?",
        (plan_id,)).fetchone()[0]


def look_history(con: sqlite3.Connection, plan_id: int) -> list[dict]:
    cur = con.execute(
        "SELECT look_index, looked_at, n_observations, n_regimes, point, "
        "       std_error, z_threshold, information_fraction, t_statistic, df, "
        "       p_value, fired, futile FROM evaluation_looks "
        "WHERE plan_id=? ORDER BY look_index", (plan_id,))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


@dataclass(frozen=True)
class Evaluation:
    n: int
    n_regimes: int
    brier: float | None
    bss: float | None
    reliability: float | None
    resolution: float | None
    r_between: float | None
    n_eff_ceiling: float | None
    ci_point: float | None = None
    ci_lower: float | None = None      # two-sided 95% t interval, for reporting
    ci_upper: float | None = None
    gate_fires: bool = False
    blocked_by: str | None = None
    # Sequential testing state.
    look_index: int | None = None
    n_looks: int | None = None
    z_threshold: float | None = None
    critical_lower_bound: float | None = None
    recorded: bool = False
    # Protocol v3 additions.
    benchmark: str | None = None
    completed_regimes: int | None = None
    information_fraction: float | None = None
    t_statistic: float | None = None
    df: int | None = None
    p_value: float | None = None
    p_nominal: float | None = None
    futile: bool = False
    futility_bound: float | None = None
    exclusion_rate: float | None = None
    bootstrap_lower: float | None = None   # sensitivity only (R-EVAL-2)
    bootstrap_upper: float | None = None
    corp: dict | None = None
    calibration: dict | None = None
    harm_lower: float | None = None        # anytime-valid, all scored forecasts
    harm_upper: float | None = None
    harm: bool = False

    def summary(self) -> str:
        if not self.n:
            return "no scorable observations yet"
        lines = [f"n={self.n} across {self.n_regimes} regime(s)"
                 + (f", {self.completed_regimes} complete" if
                    self.completed_regimes is not None else "")
                 + (f"; benchmark: {self.benchmark}" if self.benchmark else ""),
                 f"Brier {self.brier:.4f}  BSS {self.bss:+.4f}",
                 f"reliability {self.reliability:.5f}  "
                 f"resolution {self.resolution:.5f}  (ten fixed bins)"]
        if self.corp:
            lines.append(f"CORP  MCB {self.corp['mcb']:.5f}  DSC {self.corp['dsc']:.5f}"
                         f"  UNC {self.corp['unc']:.5f}")
        if self.calibration:
            c = self.calibration
            lines.append(f"calibration intercept {c['intercept']:+.3f} "
                         f"(se {c['intercept_se']:.3f})  slope {c['slope']:.3f} "
                         f"(se {c['slope_se']:.3f})")
        if self.r_between is not None:
            lines.append(f"r_between {self.r_between:.4f} "
                         f"(n_eff ceiling {self.n_eff_ceiling:.0f})")
        if self.exclusion_rate is not None:
            lines.append(f"exclusion rate {self.exclusion_rate:.1%}")
        if self.harm_lower is not None:
            lines.append(f"harm monitor (anytime-valid): [{self.harm_lower:+.4f}, "
                         f"{self.harm_upper:+.4f}]"
                         + ("  HARM: the model is losing to the benchmark"
                            if self.harm else ""))
        if self.blocked_by:
            lines.append(f"gate: NOT EVALUABLE — {self.blocked_by}")
        else:
            lines.append(
                f"gate: {'FIRES' if self.gate_fires else 'does not fire'} at look "
                f"{self.look_index}/{self.n_looks} (information "
                f"{self.information_fraction:.2f}) — point {self.ci_point:+.4f}, "
                f"t({self.df}) = {self.t_statistic:.2f}, p = {self.p_value:.4g} "
                f"vs {self.p_nominal:.4g} required "
                f"(boundary z={self.z_threshold:.2f}; point needed "
                f"{self.critical_lower_bound:+.4f}; 95% CI "
                f"[{self.ci_lower:+.4f}, {self.ci_upper:+.4f}]; bootstrap "
                f"sensitivity [{self.bootstrap_lower:+.4f}, "
                f"{self.bootstrap_upper:+.4f}])"
                + ("" if self.recorded else "  [DRY RUN — not recorded]"))
            if self.futility_bound is not None:
                lines.append(
                    f"futility: 90% upper bound {self.futility_bound:+.4f}"
                    + (" < Delta_min — stopping recommended (non-binding)"
                       if self.futile else ""))
        return "\n".join(lines)


def evaluate(
    con: sqlite3.Connection,
    as_of: str | None = None,
    *,
    resamples: int = 2000,
    record_look: bool = False,
    looked_at: str | None = None,
    harm_alpha: float = 0.05,
    **filters,
) -> Evaluation:
    """
    The readout for one slice, under its declared plan (protocol v3 §3.6).

    The gate statistic is a one-sided t test on k − 1 degrees of freedom over
    the means of the k **completed** regimes (R-EVAL-2), against the plan's
    benchmark, by default the contemporaneous market price (R-EVAL-5). The
    threshold is the Lan–DeMets boundary at information fraction k / K_R,
    computed exactly from the boundaries recorded at earlier looks (R-EVAL-3),
    and applied on the p-value scale: the look fires when the t p-value is at
    most 1 − Φ(b_k).

    Conditions that block the gate rather than caveating it, each reported by
    name: no declared plan; stale scores left by an unprocessed resolution
    revision; an exclusion rate above 10%; fewer than twelve completed regimes;
    no new completed regime since the last look; an exhausted schedule.

    Reported beside the gate, never deciding it: the regime bootstrap
    (sensitivity), the ten-bin Murphy terms and the CORP decomposition, the
    calibration slope, `r_between`, non-binding futility against Δ_min, and an
    anytime-valid harm monitor over every scored forecast (spine/anytime.py),
    which may be read at any time without spending the plan's alpha.

    `record_look=False` by default, so inspecting the record costs nothing. A
    look only counts — and only spends alpha — when it is written down, which is
    also the only way it can be audited later.
    """
    plan = plan_for(con, **filters)
    bench = plan["benchmark"] if plan else "base"
    obs = observations(con, as_of, benchmark=bench, **filters)
    if not obs:
        return Evaluation(0, 0, None, None, None, None, None, None, benchmark=bench,
                          blocked_by="no scorable observations")

    m = murphy(obs)
    n_regimes = len({o.regime_id for o in obs})
    r_b = estimate_r_between(obs) if n_regimes >= 2 else None
    acct = slice_accounting(con, as_of, benchmark=bench, **filters)
    complete = set(acct["complete_regimes"])
    try:
        b_ss = bss(obs)
    except ScoringError:
        b_ss = None
    harm_cs = anytime.confidence_sequence([o.diff() for o in obs], harm_alpha)
    base = dict(n=len(obs), n_regimes=n_regimes, brier=brier(obs), bss=b_ss,
                reliability=m["reliability"], resolution=m["resolution"],
                r_between=r_b,
                n_eff_ceiling=n_eff_ceiling(r_b) if r_b is not None else None,
                benchmark=bench, completed_regimes=len(complete),
                exclusion_rate=acct["exclusion_rate"],
                corp=corp_decomposition(obs), calibration=calibration_slope(obs),
                harm_lower=harm_cs.lower, harm_upper=harm_cs.upper,
                harm=harm_cs.harm)

    stale = stale_scores(con)
    if stale:
        return Evaluation(**base, blocked_by=(
            f"{len(stale)} forecast(s) scored against a superseded resolution "
            "revision; run score_all() before evaluating"))

    if plan is None:
        return Evaluation(**base, blocked_by=(
            f"no evaluation plan declared for slice "
            f"{slice_key(**filters)!r}. The number of looks must be fixed before "
            "the record accumulates (declare_plan)"))

    if acct["exclusion_rate"] > MAX_EXCLUSION_RATE:
        return Evaluation(**base, n_looks=plan["n_looks"], blocked_by=(
            f"exclusion rate {acct['exclusion_rate']:.1%} exceeds "
            f"{MAX_EXCLUSION_RATE:.0%}: at that scale exclusion is selection, and "
            "the slice is not evaluable (R-EVAL-7)"))

    taken = looks_taken(con, plan["id"])
    index = taken + 1
    if index > plan["n_looks"]:
        return Evaluation(**base, n_looks=plan["n_looks"], look_index=taken,
                          blocked_by=(
                              f"the schedule is exhausted: {taken} of "
                              f"{plan['n_looks']} looks already taken"))

    gate_obs = [o for o in obs if o.regime_id in complete]
    try:
        test = regime_t_test(gate_obs)
    except ScoringError as e:
        return Evaluation(**base, n_looks=plan["n_looks"],
                          blocked_by="completed regimes: " + str(e).split(".")[0])

    history = look_history(con, plan["id"])
    previous = [(h["information_fraction"], h["z_threshold"]) for h in history]
    frac = min(1.0, test.n_regimes / plan["max_regimes"])
    if index == plan["n_looks"]:
        frac = 1.0          # the final look spends whatever budget remains
    if previous and frac <= previous[-1][0]:
        return Evaluation(**base, n_looks=plan["n_looks"], look_index=taken,
                          blocked_by=(
                              "no information since the last look: "
                              f"{test.n_regimes} completed regimes gives fraction "
                              f"{frac:.3f}, not beyond {previous[-1][0]:.3f}. A "
                              "look must wait for a newly completed regime"))
    z_b = sequential.boundary(previous, frac, plan["alpha"], plan["spending"])
    p_nom = sequential.nominal_p(z_b)
    fires = test.p_one_sided <= p_nom
    required = test.required_point(p_nom)

    fut_bound = futile = None
    if plan["delta_min"] is not None:
        fut_bound = test.upper_bound(FUTILITY_LEVEL)
        futile = fut_bound < plan["delta_min"]

    try:
        boot = regime_bootstrap_ci(gate_obs, resamples=resamples, alpha=0.05)
        b_lo, b_hi = boot.lower, boot.upper
    except ScoringError:
        b_lo = b_hi = None

    if record_look:
        con.execute(
            """INSERT INTO evaluation_looks
               (plan_id, look_index, looked_at, n_observations, n_regimes,
                point, std_error, z_threshold, information_fraction,
                t_statistic, df, p_value, fired, futile)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (plan["id"], index,
             timeutil.canonical(looked_at) if looked_at else _now(),
             len(gate_obs), test.n_regimes, test.point, test.std_error,
             z_b if z_b != float("inf") else 1e9, frac,
             test.t if abs(test.t) != float("inf") else
             (1e9 if test.t > 0 else -1e9),
             test.df, test.p_one_sided, 1 if fires else 0, 1 if futile else 0))
        con.commit()

    return Evaluation(**base, ci_point=test.point, ci_lower=test.lower95,
                      ci_upper=test.upper95, gate_fires=fires,
                      look_index=index, n_looks=plan["n_looks"],
                      z_threshold=z_b, critical_lower_bound=required,
                      recorded=record_look, information_fraction=frac,
                      t_statistic=test.t, df=test.df, p_value=test.p_one_sided,
                      p_nominal=p_nom, futile=bool(futile),
                      futility_bound=fut_bound,
                      bootstrap_lower=b_lo, bootstrap_upper=b_hi)


def calibration(con: sqlite3.Connection, bins: int = 10, **filters) -> list[dict]:
    """
    Calibration table from the record. Reported *alongside* skill, never instead.

    §3.4: a positive Brier Skill Score can come entirely from resolution while
    reliability stays poor, so passing the gate demonstrates skill and not
    calibration. `Evaluation` carries both terms for the same reason.
    """
    obs = observations(con, **filters)
    return calibration_curve(obs, bins=bins) if obs else []


def slices(con: sqlite3.Connection) -> list[dict]:
    """
    Every (kind, model version, family) combination present, with its count.

    Exists so that "evaluate the record" cannot quietly mean "average over
    things that should not be averaged". Look here before choosing filters.
    """
    cur = con.execute(
        """SELECT f.forecast_kind, f.model_version, pr.event_family,
                  COUNT(*) AS n, COUNT(DISTINCT f.regime_id) AS regimes
           FROM forecasts f JOIN propositions pr ON pr.id = f.proposition_id
           GROUP BY 1,2,3 ORDER BY n DESC""")
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]
