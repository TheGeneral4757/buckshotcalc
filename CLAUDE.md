# CLAUDE.md — BuckshotCalc

**Gamble Limited Ltd — Internal. Confidential. Private repository.**

Read [`SPEC.md`](SPEC.md) before writing any code. It is the contract; this file
is the working agreement layered on top of it.

## What this is

An exact memoized-expectimax solver for Buckshot Roulette, plus a Textual TUI
that surfaces its recommendation in real time. v1 solves against the Dealer's
known deterministic policy. Objective: maximize `P(player wins the current
round)` — a single float in `[0, 1]`. There is no risk parameter; health is
already in the math.

## Non-negotiables

1. **Do not invent game rules.** If it is not in SPEC.md §3, it is not
   established. Use the stated default and add an entry to SPEC.md §15.
2. **Do not hardcode anything that lives in `rules.toml`.** Damage values, HP
   options, shell counts, the Dealer's item priority order, the adrenaline cap —
   all of it is loaded. A grep for a literal `2` next to the word "damage" is a
   bug.
3. **The engine is pure stdlib.** `buckshotcalc/engine/` may import only the
   standard library. No `textual`, no `rich`, no third-party anything. It must
   stay importable and testable headless. `buckshotcalc/sim/` is stdlib too.
   Third-party deps live only in `buckshotcalc/tui/`.
4. **Build in milestone order** (SPEC.md §14). Do not start a milestone before
   its predecessor's acceptance criteria pass.
5. **Never leak the player's knowledge into the Dealer's decisions.** The Dealer
   knows a slot only if it resolved that slot itself (`GameState.dealer_knows`).
   This is the single easiest way to make every recommendation silently wrong.
   Read [`docs/dealer-knowledge.md`](docs/dealer-knowledge.md) before touching
   `dealer.py` or the chance-node logic in `solver.py` — it settles when to
   branch on the Dealer's private information, and why branching at the wrong
   moment inflates every reported win probability.

## Layout

```
buckshotcalc/
  engine/     state.py rules.py actions.py solver.py dealer.py   (stdlib only)
  tui/        app.py panels.py theme.py                          (textual/rich)
  sim/        montecarlo.py corpus.py tables.py                  (stdlib only)
  rules.toml  authoritative game constants — SPEC.md §10
tests/        pytest suite
docs/
```

`rules.toml` lives at `buckshotcalc/rules.toml` (SPEC.md §11) and is packaged
with the wheel. `engine/rules.py` resolves it relative to the package; every
other module takes a loaded `Rules` object, never a path.

## Environment

```bash
uv venv && uv pip install -e ".[dev]"   # already done; .venv/ exists
.venv/bin/pytest                        # run tests
.venv/bin/ruff check buckshotcalc tests # lint
.venv/bin/python -m buckshotcalc.tui.app
```

Python ≥3.11 (`tomllib`). The venv runs 3.13. Always invoke `.venv/bin/python`
and `.venv/bin/pytest` — there is no activated shell.

## Code conventions

- `from __future__ import annotations` at the top of every module.
- All state is `@dataclass(frozen=True, slots=True)`. States are memo keys;
  everything reachable from `GameState` must be hashable and immutable
  (`tuple`, `frozenset`, `int`, `bool`, never `list`/`dict`/`set`).
- Type-annotate every public function. Prefer `IntEnum` for wire-ish values.
- Docstrings cite the spec section they implement: `"""... (SPEC.md §6.1)"""`.
  A reviewer must be able to check a transition against the table without
  reconstructing intent.
- Comments explain *why*, particularly where a rule is `ASSUMED` or `LIKELY` —
  name the confidence level so it is greppable.
- No `print` in engine or sim library code. Harnesses get a `main()`.

## Correctness discipline

- Probabilities are floats in `[0, 1]`. Every chance node's branch weights sum
  to 1.0; assert it in tests, not in hot paths.
- The `ChamberState` invariant — `slots.count(None) == unknown_live +
  unknown_blank` — is checked in `__post_init__` and property-tested.
- Canonicalize before hashing (SPEC.md §5.3). An uncanonicalized memo table is
  not a correctness bug but it is a performance one, and it hides state-identity
  bugs.
- The Inverter on an unresolved shell is a **chance node**, not a flip
  (SPEC.md §5.2). A counts-only model cannot express it. This is the most
  likely place for a subtly wrong implementation — test it explicitly.
- `saw + beer` keeps the saw (only a shot resets it; SPEC.md §3.2). It must stay
  reachable in the action space.

## Testing

Every milestone lands with its tests in the same change. Tests go in
`tests/test_<module>.py`. Hand-computed exact values for small positions
(SPEC.md §12.3) are the backbone — a test that only asserts "runs without
raising" is not a test. Mark Monte Carlo and reload-fixed-point tests `slow`.

## Open questions

SPEC.md §15 lists the open ones. Each is a question about the *game*, and each is a
`rules.toml` edit rather than a code change. If implementation surfaces a
fourteenth, add it there rather than deciding it in code.

Engineering decisions are different: they are ours, they have measurable
tradeoffs, and they go in [`docs/decisions-pending.md`](docs/decisions-pending.md)
with the numbers behind them. If you hit a choice that is genuinely the
operator's — a cost/accuracy dial, a change to committed behaviour that is
defensible either way — record it there with what you measured, and do not
settle it silently in a commit.
