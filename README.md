# BuckshotCalc

An exact expectimax solver for Buckshot Roulette, with a live TUI.
MIT licensed.

A real-time decision assistant for **Buckshot Roulette**. Feed it what happens at
the table; it returns the play with the highest probability of winning the round,
ranked against every alternative, with the reasoning behind it.

Not a shell-odds calculator — an exact game-tree solver. Anyone can compute
`live / (live + blank)`. The value is in the decisions that ratio doesn't answer:
whether an information item is worth spending, whether a marginal gamble is
correct at your current health, and when the Dealer's own policy will beat it for
you.

## Install

Python ≥ 3.11.

```bash
pip install buckshotcalc-1.0.0.dev0-py3-none-any.whl   # from the Releases page
buckshotcalc                                            # launch the TUI
```

Or from source:

```bash
git clone https://github.com/thestrongest/BuckshotCalc
cd BuckshotCalc
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m buckshotcalc.tui.app
```

**First run needs a reload table.** The solver's `V_reload` fixed point is a
one-time precompute; until it exists the TUI shows a yellow
`RELOAD TABLE NOT BUILT` and withholds recommendations rather than guessing.
See below.

## Status

v1 is feature-complete: solver, Dealer policy, TUI, Monte Carlo harness,
agreement corpus, item-value tables. The full-scale acceptance run
(SPEC.md §12.1) has not been executed yet, and the open engineering
decisions are tracked in
[`docs/decisions-pending.md`](docs/decisions-pending.md).

- [`SPEC.md`](SPEC.md) — full engineering specification, including the
  §0.1 non-negotiables any contributor should read first.
- [`rules.toml`](buckshotcalc/rules.toml) — authoritative game constants, each
  with a confidence level. The solver is only as correct as this file.

## Building the reload table, and running a simulation

The reload fixed point (SPEC.md §7.4) is the expensive part. Build it once —
it is cached to disk under `~/.cache/buckshotcalc/`, keyed by the rules
fingerprint, so this is paid per `rules.toml`, not per run:

```bash
# ~2.4 h under CPython
.venv/bin/python -m buckshotcalc.sim.reload_bench build --game-mode don

# ~1 h under PyPy (2.5x measured, identical results, no code change)
PYTHONPATH=$PWD pypy3 -m buckshotcalc.sim.reload_bench build --game-mode don
```

Either way it prints a per-sweep progress line with a live ETA — the residual
falls by a roughly constant factor each sweep, so after the second sweep the
estimate is real rather than a guess. The cache is plain JSON and portable
between interpreters: build it under PyPy, use it from the CPython TUI.

It prints where it got to and exits immediately if the table is already
cached. (`full` and `single` are the *benchmark* subcommands — they
deliberately bypass the cache so they always do real work, and leave nothing
behind.)

Then run the §12.1 validation harness against Double or Nothing:

```bash
.venv/bin/python -m buckshotcalc.sim.montecarlo --mode don --positions 100 --trials 100000
```

It prints the worst positions by statistical significance and by raw error,
then the §12.1 acceptance line: how many positions have
`|predicted − empirical| >= 0.01` (acceptance requires zero). Start smaller
(`--positions 20 --trials 5000`) for a quick signal; the full run is long.

Useful flags: `--seed` (position selection and rollouts — note it does *not*
vary the reload table's own sampling error, which is fixed per rules file),
`--rules` to point at an alternate `rules.toml`, `--top` for how many
positions to list.

Worker count for the precompute is `solver.reload_workers` in `rules.toml`
(`-1` = every visible core, the default; `0`/`1` = serial), overridable per
run with `BUCKSHOTCALC_RELOAD_WORKERS`.

**Editing `rules.toml` invalidates the cached table** and re-rolls its
item-draw sample — the next run rebuilds from scratch. See
[`docs/decisions-pending.md`](docs/decisions-pending.md) item 1.

## Design in one paragraph

Shooting yourself with a blank costs nothing *and* returns the turn to you, so
the naive baseline is "shoot yourself when `P(blank) >= 50%`". Every interesting
decision is a deviation from that baseline driven by lethality, turn economy,
item leverage, and the value of information. The solver derives all four from
the game tree rather than encoding them as rules, and maximizes exactly one
quantity: `P(win the current round)`.

## Roadmap

| Version | Scope |
|---|---|
| **v1** | Dealer mode. Exact solver against the Dealer's deterministic policy. All base + Double or Nothing items. TUI, item-value tables, Monte Carlo verification |
| **v2** | Multiplayer heads-up. CFR engine with mixed strategies and information-leakage warnings |
| **v3** | Adaptive opponent profiling; 3–4 player support |

## Stack

Python ≥3.11 · [Textual](https://textual.textualize.io/) TUI · stdlib `tomllib` ·
`pytest`. The engine is pure stdlib and remains importable without the TUI.

## Contributing

Start at [`SPEC.md` §0.1](SPEC.md), which states the rules the codebase is
built on. The short version:

- Do not invent game rules. If it isn't in SPEC §3, it isn't established —
  add an open question to §15 instead.
- Do not hardcode anything that lives in `rules.toml`.
- `engine/` and `sim/` are pure stdlib; third-party deps live only in `tui/`.
- Never leak the player's knowledge into the Dealer's decisions. Read
  [`docs/dealer-knowledge.md`](docs/dealer-knowledge.md) before touching
  `dealer.py` or the chance-node logic in `solver.py`.
- Correctness is verified two ways (SPEC §12), and neither is optional — a
  wrong solver looks exactly as confident as a correct one.

```bash
.venv/bin/pytest -q -m "not slow"   # the regression net
.venv/bin/pytest -q -m slow         # Monte Carlo + fixed-point acceptance
.venv/bin/ruff check buckshotcalc tests
```

---

*MIT licensed — see [LICENSE](LICENSE).*
