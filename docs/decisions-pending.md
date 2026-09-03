# Pending engineering decisions

**Gamble Limited Ltd — Internal.**

Open decisions that are *ours*, not the game's. Game-rule uncertainty belongs in
[`SPEC.md`](../SPEC.md) §15 and is resolved by editing `rules.toml`; this file is
for engineering choices that implementation surfaced, that have a real tradeoff,
and that nobody has yet made. Each entry records what was measured, what the
options cost, and what is blocked until it is settled.

Add to this file rather than deciding in code. Remove an entry when it is
settled, and say where it was settled.

---

## 1. The reload precompute tuning dial — cost against accuracy

**Status: open. Blocks the §12.1 full-scale acceptance run, and therefore M5's
own acceptance criterion.**

`solver.reload_item_draw_samples` sets both how long the fixed point takes and
how accurate its table is, and the two cannot be set independently:

| samples | per sweep | table standard error |
|---|---|---|
| 64 (shipped) | ~19 min | ±0.0067 |
| ~113 | ~34 min | ±0.005 |

SPEC §12.1 accepts `|predicted − empirical| < 0.01`. At the shipped 64 samples
the reload table alone consumes two thirds of that budget before the search
contributes any error at all. Sweeps to convergence: **unknown — no full-scale
run has ever completed.** See SPEC §7.7 for the full measurement table.

This is a one-time cost whose result lands in the fingerprint-keyed disk cache,
so hours may well be acceptable. Nobody has decided.

## 2. Bounding the fixed point's memo — measured, not applied

**Status: open, recommended.**

The constraint on the precompute is memory, not CPU. Measured: 869k memo
entries for one table key; 2.09M for four keys sharing one memo; ~15M
extrapolated across all 29. Clearing the scratch memo per table key caps peak at
~869k for **+20% time, −58% peak memory**.

This is what turns "cannot complete" into "completes" and is close to
unambiguous, but it is still a deliberate tradeoff on committed code, so it is
recorded here rather than applied unilaterally. It composes with SPEC §7.7's
item 1 (parallelizing across keys), which bounds memory the same way as a side
effect and would make this redundant.

## 3. SPEC §12.1's acceptance criterion has never actually been run

**Status: open, follows from 1 and 2.**

M5's harness is built and its sensitivity is characterised, but the headline
check — 100 positions × 100k trials against shipped `rules.toml` — has not been
executed, because it blocks on the precompute above. Everything measured so far
is at `SMALL_OVERRIDES` scale.

Consequence to keep in view: **a zero-discrepancy result at reduced scale is not
the same as a passing acceptance run.** At 3000 trials/position the harness
detects errors of roughly ±0.03; at the mandated 100k it would detect ±0.005.
Errors between those two figures are currently invisible to us.

## 4. §15.9's Dealer-phone bias is unmeasured, not measured-as-zero

**Status: open.**

M5 measured the §15.9 bias at `SMALL_OVERRIDES` scale and found it
statistically indistinguishable from zero. That is the expected result whether
or not a real effect exists: the effect only fires when the Dealer's phone
triggers early count-closure, which is rare at small shell counts. It is
evidence of nothing yet, and SPEC §15.9 records that the bias runs *upward*.

Re-measure at production scale once decision 1 is settled. Do not let the
reduced-scale null propagate into anyone's confidence.

---

## Settled

- **§15.13, the reload table's blindness to carried-over items** — measured in
  M5 with an empty-rack control arm: the net effect is **+0.03 to +0.09,
  positive**, i.e. the table systematically *undervalues* holding items into a
  reload. Direction settled; magnitude at shipped scale still unknown (blocked
  on decision 1). Recorded in SPEC §15.13 and in `sim/montecarlo.py`.
- **SPEC §3.3's "beer in the Dealer's hands usually helps you"** — found in M6
  to be position-dependent, with the sign flipping between a tied count and a
  live majority. Recorded as SPEC §15.14; it is a correction to the advice,
  not to the rules, so it needs no `rules.toml` key.
- **Native (Rust) engine core** — considered and declined for v1; the reasoning
  and the conditions under which it could be revisited are in SPEC §7.7.
