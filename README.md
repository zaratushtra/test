# SPINE

Structural forecasting with auditable pre-registration, evaluated against
prediction markets.

**Protocol (normative):** [`SPINE-PROTOCOL-V3.md`](SPINE-PROTOCOL-V3.md): every rule has an
identifier and a status, and §16 says which code enforces it. v2, with the derivations, is in
[`docs/history/`](docs/history/SPINE-DESIGN-V2.md). Why v3 changed what it changed:
[`docs/PROTOCOL-REVIEW.md`](docs/PROTOCOL-REVIEW.md).
**How to run it:** [`docs/RUNNING.md`](docs/RUNNING.md)

## Status

| Phase | State | Evidence |
|---|---|---|
| 0 · Feasibility | **partly resolved** | Jurisdiction declared: UK, **paper-only** posture (protocol §2.1). Market screen still needs network access from a host outside the build sandbox. PolyBench audit complete (failed — see `PHASE0-FINDINGS.md`). |
| 1 · Ledger & registry | **passed** | `tests/test_phase1.py`, `db/test_schema_v2.py` — see `docs/PHASE1-REPORT.md` |
| 2 · Narrow forecasting | **passed on fixtures** | `tests/test_phase2.py`, `tests/test_phase2b.py`, `tests/test_e2e.py`. Scoring, decision, models, ablations and the contract registry are built and joined; only *live* market data is blocked on network access. See `docs/PHASE2-REPORT.md` |
| — · Evidence pipeline | **built, fixtures only** | `tests/test_evidence.py` — ingestion, deduplication, effective sources, claims, contradictions, influence budget. See `docs/EVIDENCE-REPORT.md` |
| — · Shadow execution | **built, fixtures only** | `tests/test_shadow.py` — recorded books, queue position, cancellation latency, adverse selection. See `docs/SHADOW-EXECUTION-REPORT.md` |
| — · Reference classes | **built** | `tests/test_refclass.py` — frozen rosters, content-addressed selection rules, hazard forecasts that reconstruct |
| — · Controls (§5, §8, §11) | **built, fixtures only** | Leases, sizing, splits, conditional probability, the governance record. See `docs/CONTROLS-REPORT.md` |
| — · Evaluation loop | **built, fixtures only** | `tests/test_evaluate.py` — scores, exclusions, settlement divergence, the dependence DAG. See `docs/EVALUATION-REPORT.md` |
| — · Signal collection | **built, fixtures only** | `tests/test_collect.py` — predeclared anchored queries, RSS/Atom, hostile-input guards, provenance |
| 4 · Container | **built** | `tests/test_serve.py` — scheduled collector, clean SIGTERM, restart safety, no secret mechanism. `Dockerfile`, `serve.py` |
| — · Venue access & cycle | **built, offline-validated** | `tests/test_venue.py` — `run_cycle.py` runs the whole cycle in one command. See `docs/RUNNING.md` |
| 2b · Instrument correction | **passed** | The seven protocol-v3 DEFECTs on the evaluation path are ENFORCED, and `phase1/gate_calibration.py` measures nominal error rates: 2.25% at 12 regimes (nominal 2.5%), 2.45% with 77.9% power over 52 looks, market slope 1.05 on a calibrated market. `tests/test_stats.py` checks the numerics against published values |
| 3 · Prospective evaluation | blocked | Needs live data, calendar time, and the operator's plan: ≥12 regimes of pre-registered forecasts |
| 5 · Readout | specification | — |

**Paper only.** Operations are UK-based, where Polymarket is close-only on both
frontend and API. Live trading is out of scope; the decision layer is a research
instrument that measures whether an edge *would have* survived execution and
costs. No account, wallet or KYC is involved at any point.

Nothing here demonstrates predictive skill. Phases 0–2 cover feasibility,
integrity and plumbing only.

## Layout

```
SPINE-PROTOCOL-V3.md      the protocol: requirements, statuses, enforcing code
PHASE0-FINDINGS.md        Phase 0 results, including the PolyBench retraction
db/schema_v2.sql          33 STRICT tables; the guards live here, not in Python
db/test_schema_v2.py      probe suite — every finding an external review raised
spine/                    canonicalisation, hash chain, evidence ledger
phase0/                   market screen, vintage audit, throughput pilot
phase1/serial_dependence.py   the analysis that invalidated the original gate
phase1/sequential_peeking.py  what unbudgeted peeking costs, and the fix
phase1/gate_calibration.py    the gate's error rates and power, v2 against now
spine/registry.py         screened markets -> contracts; rules-version identity
spine/evidence.py         signals -> claims -> contract effects; the influence budget
spine/shadow.py           recorded books, queue fills, markouts, adverse selection
spine/params.py           every tunable number, with how it was arrived at
spine/lease.py            expiring health leases; halt vs lapse (§11.1)
spine/conditional.py      total probability, and the coordination guess (§5.4, §5.5)
spine/splits.py           temporal splits that purge late-resolving examples (§8.3)
spine/sizing.py           position limits from loss, liquidity, uncertainty (§11.2)
spine/untrusted.py        text and links from the open internet (§11.3)
spine/refclass.py         freeze a reference class from its roster; load it back
spine/timeutil.py         one canonical timestamp; point-in-time comparison depends on it
spine/evaluate.py         resolutions -> scores -> verdict; settlement divergence
spine/sequential.py       exact group-sequential boundaries (recursive integration)
spine/anytime.py          anytime-valid harm monitor (empirical-Bernstein sequence)
spine/stats.py            t, Gamma, logistic MLE, isotonic regression; stdlib only
spine/collect.py          query-driven RSS/Atom collection, anchored to propositions
spine/venue.py            Gamma + CLOB read access; no auth path exists
run_cycle.py              one operating cycle: screen -> register -> record books
serve.py                  the scheduled collector: interval passes, clean SIGTERM
Dockerfile                stdlib-only image; non-root, read-only, no secrets
tests/test_phase1.py      Phase 1 validation
tests/test_phase2.py      Phase 2 validation — scoring, decision
tests/test_phase2b.py     Phase 2 validation — models, ablations
tests/test_stats.py       numerics against published values; error rates by simulation
tests/test_evidence.py    evidence pipeline validation
tests/test_shadow.py      shadow execution validation
tests/test_params.py      the registry as a gate: no unregistered constants
tests/test_lease.py       leases, halts, and the stale-book bug
tests/test_conditional.py the dropped branch, and a 198x sensitivity band
tests/test_scale.py       the hot paths at a year of record, not fixture size
tests/test_concurrent.py  two processes, one database
tests/test_refusals.py    every guard fires and explains itself
tests/trace_refusals.py   measures which raise sites any suite reaches
tests/interop_jcs.py      canonical form against ECMAScript, the spec's own authority
tests/interop_rfc3161.py  timestamp receipts against OpenSSL, in both directions
tests/test_tsa.py         receipts parsed, bound to a head, and what counts as coverage
tests/test_splits.py      purging, embargo, leakage verification
tests/test_sizing.py      sizing, concentration, and not n_eff
tests/test_untrusted.py   bidi overrides, hostile links, SQL parameterisation
tests/test_refclass.py    freezing, immutability, hazard reconstruction
tests/test_timeutil.py    timestamp canonicalisation and the ordering bug
tests/test_docs.py        the documents' claims, checked against the code
tests/test_serve.py       signals, failure handling, restart safety
tests/test_evaluate.py    scoring the record, exclusions, the DAG
tests/test_collect.py     feed parsing, hostile input, provenance
tests/test_venue.py       venue parsing and the cycle, offline
tests/test_e2e.py         end-to-end: screen -> registry -> ledger -> score -> decide
run_tests.py              runs every suite
docs/                     phase reports, the external review, and its disposition
docs/DATA-SOURCES.md      free/OSS sources and what each actually requires
docs/history/             superseded documents: v1, and the v2 design
```

## Validation

```bash
python3 run_tests.py              # 24 suites, 1372 checks
python3 run_tests.py --docs       # and check what the documents claim
python3 tests/trace_refusals.py --verify   # every guard is reached by some test
python3 tests/interop_jcs.py              # RFC 8785 conformance, against Node's V8
python3 tests/interop_rfc3161.py          # RFC 3161 receipts, against OpenSSL
```

The third reports **254 of 254 raise sites in `spine/` reached** — every refusal in the project
is fired by some test, so none of them is a guard whose condition is inverted, or one that crashes
on the way to raising. Two of them were guards that cannot fire in a working
environment — the serialiser's own type check, which `canonicalise()` validates ahead of, and the
runtime-capability gate, which by construction never trips on a machine that can run this. One
turned out to be genuinely unreachable and was removed rather than excused: the DER reader checked
for the end of input in two places, and `parse_der`'s own empty-input check meant nothing could
ever reach the other. Merging them is the honest fix, since a guard nothing can reach is a guard
nobody has checked.

The second one matters more than it sounds. These documents make specific,
checkable assertions — suite counts, file layouts, schema versions, section
cross-references, measured figures cited as reasons for design choices — and
every one can quietly become false. A document that is confidently wrong is worse than one that says
nothing, because it gets believed.

Individually:

```bash
python3 tests/test_timeutil.py    # timestamp canonicalisation
python3 db/test_schema_v2.py      # schema guarantees
python3 tests/test_phase1.py      # ledger, chain, availability discipline
python3 tests/test_phase2.py      # scoring, decision, abstention
python3 tests/test_phase2b.py     # models, hazard, ablations
python3 tests/test_evidence.py    # ingestion, dedup, n_eff, influence budget
python3 tests/test_shadow.py      # books, queue position, markouts
python3 tests/test_collect.py     # feeds, XML guards, provenance
python3 tests/test_evaluate.py    # scores, settlement, dependence DAG
python3 tests/test_venue.py       # book parsing, units, the cycle
python3 tests/test_e2e.py         # the whole pipeline on one dataset
python3 phase1/serial_dependence.py    # power and serial dependence analysis
python3 phase1/sequential_peeking.py   # cost of peeking; alpha-spending check
python3 phase1/gate_calibration.py     # the gate's error rates, v2 against now
```

The end-to-end suite is the one that matters most and the one that was missing
longest. Everything else validates a module against fixtures shaped for that
module, which is how two components can both pass and still not join.

Stdlib only; no installs. Requires **Python 3.11+** and SQLite 3.37+.
`ledger.connect()` checks both by trying them rather than comparing version
strings — the floor was documented as 3.10 until a capability check found that
`datetime.fromisoformat` only handles one- and two-digit fractional seconds
from 3.11, a form real feeds emit.

## Five results worth knowing before reading anything else

**The probability firewall was removed.** Capping the probability of an event by
horizon class confuses it with confidence in the estimate; the v1 schema rejected
a legitimate 2% ten-day forecast. Estimate, uncertainty and trading permission
are now separate. Cap exposure, never the probability of reality.

**The original validation gate was invalid, not merely slow.** A cluster
bootstrap over weeks cannot see a component shared across all weeks, and fires on
pure noise up to 38% of the time — running longer makes it marginally worse.
Scoring now groups by `regime_id` and requires at least 12 independent regimes —
and `spine/scoring.py` exports no week-level bootstrap at all, so the invalid
path cannot be taken by accident.

**Lexical similarity finds duplication, not events.** Two independent reports of
one committee vote shared two content words out of thirty-five — Jaccard 0.061,
shingle overlap 0.000. No threshold separates that from unrelated text, because
independent reporting of the same event *is* lexically unrelated; that is what
makes it independent. Signal collection is therefore query-driven from the
contract registry, and text similarity is used only for the job it is good at:
collapsing syndicated copies. See `docs/EVIDENCE-REPORT.md` §3.

**Point-in-time correctness was format-fragile.** Every retrieval in this
project is a string comparison, and `datetime.isoformat()` drops the fractional
part on a whole second — so `'...T13:00:00Z'` sorts *after* `'...T13:00:00.000Z'`
and a forecast recorded at an instant was invisible to a decision made at that
same instant. One canonical format, seventeen schema `CHECK ... GLOB`
constraints, and a ledger that validates rather than coerces the hash-committed
field. See `docs/EVALUATION-REPORT.md` §1.

**Three quarters of the tunable numbers are declared, not measured.** `spine/params.py`
registers every one with its provenance — `measured` (and which simulation
produced it), `derived` (and from which identity), `external` (with a date,
because those expire), or `declared`. **35 of 45 are `declared`**: somebody chose
them and nothing in this repository supports them. That is an honest state for a
project with no record yet, and it is worth being able to read in one go rather
than inferring from a dozen scattered constants that all look equally like facts.

A `declared` parameter must name what would replace it, or the registry refuses
to construct it — a declared parameter with no replacement path is
indistinguishable from a measurement nobody made. `python3 spine/params.py`
prints the list.
