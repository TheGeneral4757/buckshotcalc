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

## 5. Whether the TUI should auto-start the reload-table build in the background

**Status: open. Introduced in M7.**

The TUI (`buckshotcalc/tui/app.py`) checks `Solver.has_cached_reload_table()`
before ever calling `evaluate`/`value`, and never triggers `_compute_reload_table`
itself: with no cache on disk it shows a persistent yellow "RELOAD TABLE NOT
BUILT" status and stays there for the whole session rather than attempting
(and hanging on, per decision 1's numbers) a build.

The alternative — kick off `solver.reload_value(...)` in a background thread
worker at startup, non-blocking by construction (`asyncio.to_thread`) — was
considered and declined for this milestone. It would not violate the "never
block the UI" constraint (SPEC.md §7.5/§7.7: it is not on the render or event
path either way), but it silently commits the machine to burning a full core
for the length of the ~19-minute-per-sweep, never-yet-completed build, every
session, with no operator opt-in. That is a real cost/UX tradeoff — CPU/battery
against "recommendations become available if you leave it running long enough"
— and CLAUDE.md is explicit that this kind of dial belongs here, not in a
silent default buried in `app.py`.

Nobody has decided whether the auto-build default is worth it, or whether it
should instead be an explicit operator action (which would need a new keybind,
since §9's table is otherwise full — also unresolved, see SPEC.md §15.15's
sibling problem of extending the input model). Blocks: recommendations are
unavailable out of the box against the shipped `rules.toml` until either this
is decided or decision 1 is settled and a table is committed/cached ahead of
time.

## 5. Auto-building the reload table in the background

**Status: open.**

M7 will not start a reload-table build on its own: at shipped scale that is
~19 min/sweep of CPU burned for the length of a session with no operator
consent, and the operator may simply not need reload values in the position
they are actually in. The TUI instead shows a persistent yellow
`RELOAD TABLE NOT BUILT` condition and declines to recommend.

The alternative — build on launch, or on first approach to an empty chamber —
would make the tool useful in late-load positions without a manual step, at
the cost of an unannounced multi-minute CPU burn. Depends on decision 1.

## 6. Our belief cannot represent a mixture, and two Dealer actions need one

**Status: open. Found in M7 review; recorded as SPEC.md §15.16(b).**

`GameState` holds one chamber, so our belief is always a single point. That is
correct for everything we observe, and for the Dealer's Glass (private value,
*known* slot). It is wrong for the Dealer's Inverter on an unresolved shell:
that is a chance node we do not observe, so our true posterior is a mixture
over both branches. M7 asks the operator for the pre-flip value they cannot
know, which fabricates knowledge rather than merely misplacing it.

Options, unmeasured: (a) forbid the entry and mark the chamber degraded until
the next observation collapses it; (b) let `Session` hold a weighted set of
candidate `GameState`s and have the TUI report an averaged `P(win)`; (c) accept
the over-commitment and document it. (b) is the correct model and the most
invasive — it changes what "the state" means everywhere above the engine.

Same shape, lower stakes: the Dealer's Burner Phone (§15.16(a)) picks a slot we
cannot see, so `dealer_knows` gets an operator's guess.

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
- **M7's two interaction affordances** — arrow-key navigation and the `[?]`
  help overlay were both left unbuilt by the milestone and are now done.
  Arrows walk whatever is choosable (a prompt's options, else the mover's
  held items) and `enter` submits the selected key through the ordinary key
  dispatch, so an arrow can never reach a branch a keypress could not; the
  selection is rendered, and mono-tested, because a cursor the operator
  cannot see is not navigation.
- **Native (Rust) engine core** — considered and declined for v1; the reasoning
  and the conditions under which it could be revisited are in SPEC §7.7.
